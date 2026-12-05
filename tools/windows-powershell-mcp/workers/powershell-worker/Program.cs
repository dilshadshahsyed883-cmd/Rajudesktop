using System.Collections.Concurrent;
using System.Text.Json;
using System.Text.Json.Serialization;
using WindowsPowerShellMcp.Worker;

var host = new WorkerHost();
return await host.RunAsync();

internal sealed class WorkerHost
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull
    };

    private readonly RunspaceSessionManager _sessions = new();
    private readonly ConcurrentDictionary<string, CancellationTokenSource> _jobs = new();
    private readonly ConcurrentDictionary<string, Task> _runningJobs = new();
    private readonly SemaphoreSlim _outputGate = new(1, 1);
    private long _jobCounter;

    public async Task<int> RunAsync()
    {
        await WriteAsync(new { type = "worker.ready", protocolVersion = 1 })
            .ConfigureAwait(false);

        try
        {
            while (await Console.In.ReadLineAsync().ConfigureAwait(false) is { } line)
            {
                if (string.IsNullOrWhiteSpace(line))
                {
                    continue;
                }

                try
                {
                    using var document = JsonDocument.Parse(line);
                    var root = document.RootElement;
                    var requestId = GetString(root, "id") ?? Guid.NewGuid().ToString("N");
                    var type = GetString(root, "type");

                    if (string.IsNullOrWhiteSpace(type))
                    {
                        await WriteAsync(new
                        {
                            type = "error",
                            requestId,
                            error = "Request type is required."
                        }).ConfigureAwait(false);
                        continue;
                    }

                    var payload = root.TryGetProperty("payload", out var value)
                        ? value
                        : default;

                    if (type == "worker.shutdown")
                    {
                        await WriteAsync(new { type = "response", requestId, success = true })
                            .ConfigureAwait(false);
                        break;
                    }

                    await HandleRequestAsync(requestId, type, payload).ConfigureAwait(false);
                }
                catch (JsonException exception)
                {
                    await WriteAsync(new
                    {
                        type = "error",
                        error = "Invalid JSON request.",
                        detail = exception.Message
                    }).ConfigureAwait(false);
                }
                catch (Exception exception)
                {
                    await WriteAsync(new
                    {
                        type = "error",
                        requestId,
                        error = exception.Message
                    }).ConfigureAwait(false);
                }
            }

            foreach (var cancellation in _jobs.Values)
            {
                cancellation.Cancel();
            }

            var running = _runningJobs.ToArray();
            if (running.Length > 0)
            {
                await Task.WhenAll(running).ConfigureAwait(false);
            }

            return 0;
        }
        finally
        {
            _sessions.Dispose();
            _outputGate.Dispose();
        }
    }

    private async Task HandleRequestAsync(
        string requestId,
        string type,
        JsonElement payload)
    {
        switch (type)
        {
            case "session.create":
            {
                var name = GetString(payload, "name") ?? "default";
                var cwd = GetString(payload, "cwd");
                var session = _sessions.CreateSession(name, cwd);
                await WriteAsync(new
                {
                    type = "response",
                    requestId,
                    success = true,
                    session
                }).ConfigureAwait(false);
                break;
            }
            case "session.list":
            {
                await WriteAsync(new
                {
                    type = "response",
                    requestId,
                    success = true,
                    sessions = _sessions.ListSessions()
                }).ConfigureAwait(false);
                break;
            }
            case "session.close":
            {
                var sessionId = RequireString(payload, "session_id");
                var closed = await _sessions.CloseSessionAsync(sessionId).ConfigureAwait(false);
                await WriteAsync(new
                {
                    type = "response",
                    requestId,
                    success = closed,
                    sessionId
                }).ConfigureAwait(false);
                break;
            }
            case "command.execute":
            {
                var sessionId = RequireString(payload, "session_id");
                var script = RequireString(payload, "script");
                var jobId = GetString(payload, "job_id") ?? $"job_{Interlocked.Increment(ref _jobCounter)}";
                var timeoutMs = GetInt32(payload, "timeout_ms", 120_000);

                if (timeoutMs < 0)
                {
                    throw new ArgumentOutOfRangeException(
                        "timeout_ms", "Timeout must be zero (no timeout) or a positive number.");
                }

                var cancellation = new CancellationTokenSource();
                if (!_jobs.TryAdd(jobId, cancellation))
                {
                    cancellation.Dispose();
                    throw new InvalidOperationException($"Job already exists: {jobId}");
                }

                await WriteAsync(new
                {
                    type = "job.accepted",
                    requestId,
                    jobId,
                    sessionId
                }).ConfigureAwait(false);

                var completion = new TaskCompletionSource<bool>(
                    TaskCreationOptions.RunContinuationsAsynchronously);
                _runningJobs[jobId] = completion.Task;
                _ = RunJobAsync(
                    requestId, jobId, sessionId, script, timeoutMs, cancellation, completion);
                break;
            }
            case "command.cancel":
            {
                var jobId = RequireString(payload, "job_id");
                var cancelled = _jobs.TryGetValue(jobId, out var cancellation);
                if (cancelled)
                {
                    cancellation!.Cancel();
                }

                await WriteAsync(new
                {
                    type = "response",
                    requestId,
                    success = cancelled,
                    jobId,
                    cancellationRequested = cancelled
                }).ConfigureAwait(false);
                break;
            }
            default:
                throw new NotSupportedException($"Unsupported worker request type: {type}");
        }
    }

    private async Task RunJobAsync(
        string requestId,
        string jobId,
        string sessionId,
        string script,
        int timeoutMs,
        CancellationTokenSource cancellation,
        TaskCompletionSource<bool> completion)
    {
        try
        {
            var result = await _sessions.ExecuteAsync(
                sessionId,
                jobId,
                script,
                timeoutMs,
                onOutput: output =>
                {
                    WriteAsync(new
                    {
                        type = "job.output",
                        requestId,
                        jobId,
                        sessionId,
                        sequence = output.Sequence,
                        stream = output.Stream,
                        text = output.Text
                    }).GetAwaiter().GetResult();
                },
                onEvent: mcpEvent =>
                {
                    WriteAsync(new
                    {
                        type = "event.publish",
                        requestId,
                        source = mcpEvent.Source,
                        eventType = mcpEvent.EventType,
                        severity = mcpEvent.Severity,
                        eventPayload = mcpEvent.EventPayload
                    }).GetAwaiter().GetResult();
                },
                cancellationToken: cancellation.Token).ConfigureAwait(false);

            await WriteAsync(new
            {
                type = "job.completed",
                requestId,
                result
            }).ConfigureAwait(false);
        }
        catch (Exception exception)
        {
            await WriteAsync(new
            {
                type = "job.failed",
                requestId,
                jobId,
                sessionId,
                error = exception.ToString()
            }).ConfigureAwait(false);
        }
        finally
        {
            _jobs.TryRemove(jobId, out _);
            _runningJobs.TryRemove(jobId, out _);
            cancellation.Dispose();
            completion.TrySetResult(true);
        }
    }

    private async Task WriteAsync(object message)
    {
        await _outputGate.WaitAsync().ConfigureAwait(false);
        try
        {
            var json = JsonSerializer.Serialize(message, JsonOptions);
            await Console.Out.WriteLineAsync(json).ConfigureAwait(false);
            await Console.Out.FlushAsync().ConfigureAwait(false);
        }
        finally
        {
            _outputGate.Release();
        }
    }

    private static string? GetString(JsonElement element, string propertyName)
    {
        return element.ValueKind == JsonValueKind.Object &&
               element.TryGetProperty(propertyName, out var value) &&
               value.ValueKind == JsonValueKind.String
            ? value.GetString()
            : null;
    }

    private static string RequireString(JsonElement element, string propertyName)
    {
        var value = GetString(element, propertyName);
        return string.IsNullOrWhiteSpace(value)
            ? throw new ArgumentException($"Payload field '{propertyName}' is required.")
            : value;
    }

    private static int GetInt32(JsonElement element, string propertyName, int defaultValue)
    {
        return element.ValueKind == JsonValueKind.Object &&
               element.TryGetProperty(propertyName, out var value) &&
               value.TryGetInt32(out var parsed)
            ? parsed
            : defaultValue;
    }
}
