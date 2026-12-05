using System.Collections.Concurrent;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Management.Automation;
using System.Management.Automation.Runspaces;

namespace WindowsPowerShellMcp.Worker;

public sealed record SessionInfo(
    string SessionId,
    string Name,
    string WorkingDirectory,
    string State);

public sealed record PowerShellOutput(
    long Sequence,
    string Stream,
    string Text);

public sealed record PowerShellEvent(
    string Source,
    string EventType,
    string Severity,
    Dictionary<string, JsonElement> EventPayload);

public sealed record ExecutionResult(
    string JobId,
    string SessionId,
    bool Success,
    bool HadErrors,
    bool Cancelled,
    bool TimedOut,
    int? NativeExitCode,
    long DurationMs,
    string? Error,
    bool OutputTruncated = false);

/// <summary>
/// Owns persistent PowerShell runspaces. Each session serializes its own commands,
/// while separate sessions may execute concurrently.
/// </summary>
public sealed class RunspaceSessionManager : IDisposable
{
    private sealed class SessionEntry(
        string sessionId,
        string name,
        string workingDirectory,
        Runspace runspace)
    {
        public string SessionId { get; } = sessionId;
        public string Name { get; } = name;
        public string WorkingDirectory { get; } = workingDirectory;
        public Runspace Runspace { get; } = runspace;
        public SemaphoreSlim CommandGate { get; } = new(1, 1);
    }

    private const int MaxSessions = 32;
    private const int MaxOutputBytesPerJob = 2 * 1024 * 1024;
    private const int MaxOutputBytesPerEvent = 64 * 1024;
    private const string McpEventTag = "WINDOWS_POWERSHELL_MCP_EVENT";

    private const string McpEventPublisherFunction = """
        function Send-McpEvent {
            [CmdletBinding()]
            param(
                [Parameter(Mandatory = $true)]
                [ValidateLength(1, 128)]
                [string]$EventType,

                [ValidateSet('debug', 'info', 'success', 'warning', 'error')]
                [string]$Severity = 'info',

                [hashtable]$Payload = @{},

                [ValidateLength(1, 128)]
                [string]$Source = 'powershell-runspace'
            )

            $event = [ordered]@{
                source = $Source
                event_type = $EventType
                severity = $Severity
                event_payload = $Payload
            }

            $json = ConvertTo-Json -InputObject $event -Depth 20 -Compress
            Write-Information -MessageData $json -Tags 'WINDOWS_POWERSHELL_MCP_EVENT' -InformationAction Continue
        }
        """;

    private readonly ConcurrentDictionary<string, SessionEntry> _sessions = new();
    private bool _disposed;

    public SessionInfo CreateSession(string name, string? workingDirectory = null)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);

        if (string.IsNullOrWhiteSpace(name))
        {
            throw new ArgumentException("A session name is required.", nameof(name));
        }

        if (_sessions.Count >= MaxSessions)
        {
            throw new InvalidOperationException(
                $"The broker session limit has been reached ({MaxSessions}).");
        }

        var directory = Path.GetFullPath(
            string.IsNullOrWhiteSpace(workingDirectory)
                ? Environment.CurrentDirectory
                : workingDirectory);

        if (!Directory.Exists(directory))
        {
            throw new DirectoryNotFoundException(
                $"The requested working directory does not exist: {directory}");
        }

        var runspace = RunspaceFactory.CreateRunspace(InitialSessionState.CreateDefault2());
        try
        {
            runspace.Open();

            using var powershell = PowerShell.Create();
            powershell.Runspace = runspace;
            powershell.AddCommand("Set-Location")
                .AddParameter("LiteralPath", directory)
                .Invoke();

            if (powershell.HadErrors)
            {
                var detail = string.Join(
                    Environment.NewLine,
                    powershell.Streams.Error.Select(error => error.ToString()));
                throw new InvalidOperationException(
                    $"Unable to set the initial working directory. {detail}");
            }

            using (var eventFunction = PowerShell.Create())
            {
                eventFunction.Runspace = runspace;
                eventFunction.AddScript(McpEventPublisherFunction, useLocalScope: false).Invoke();
                if (eventFunction.HadErrors)
                {
                    var detail = string.Join(
                        Environment.NewLine,
                        eventFunction.Streams.Error.Select(error => error.ToString()));
                    throw new InvalidOperationException(
                        $"Unable to initialize Send-McpEvent in the PowerShell session. {detail}");
                }
            }

            var sessionId = $"ps_{Guid.NewGuid():N}";
            var entry = new SessionEntry(sessionId, name, directory, runspace);

            if (!_sessions.TryAdd(sessionId, entry))
            {
                throw new InvalidOperationException("Unable to register the PowerShell session.");
            }

            return ToInfo(entry);
        }
        catch
        {
            runspace.Dispose();
            throw;
        }
    }

    public IReadOnlyList<SessionInfo> ListSessions()
    {
        ObjectDisposedException.ThrowIf(_disposed, this);

        return _sessions.Values
            .OrderBy(session => session.Name, StringComparer.OrdinalIgnoreCase)
            .Select(ToInfo)
            .ToArray();
    }

    public bool TryGetSession(string sessionId, out SessionInfo? session)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);

        if (_sessions.TryGetValue(sessionId, out var entry))
        {
            session = ToInfo(entry);
            return true;
        }

        session = null;
        return false;
    }

    public async Task<ExecutionResult> ExecuteAsync(
        string sessionId,
        string jobId,
        string script,
        int timeoutMs,
        Action<PowerShellOutput>? onOutput = null,
        Action<PowerShellEvent>? onEvent = null,
        CancellationToken cancellationToken = default)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);

        if (string.IsNullOrWhiteSpace(script))
        {
            throw new ArgumentException("A PowerShell script is required.", nameof(script));
        }

        if (script.Length > 1_000_000)
        {
            throw new ArgumentOutOfRangeException(
                nameof(script), "The script exceeds the 1 MB worker input limit.");
        }

        if (!_sessions.TryGetValue(sessionId, out var session))
        {
            throw new KeyNotFoundException($"PowerShell session not found: {sessionId}");
        }

        using var timeoutSource = new CancellationTokenSource();
        if (timeoutMs > 0)
        {
            timeoutSource.CancelAfter(timeoutMs);
        }

        using var linkedSource = CancellationTokenSource.CreateLinkedTokenSource(
            cancellationToken, timeoutSource.Token);

        var stopwatch = Stopwatch.StartNew();
        var sequence = 0L;
        var outputBytes = 0;
        var outputTruncated = false;
        var truncationNoticeEmitted = false;
        var outputSync = new object();
        var acquired = false;
        var hadErrors = false;
        int? nativeExitCode = null;
        string? error = null;

        void Emit(string stream, string text)
        {
            if (onOutput is null)
            {
                return;
            }

            lock (outputSync)
            {
                try
                {
                    var originalBytes = Encoding.UTF8.GetByteCount(text);
                    var maxEventPayload = MaxOutputBytesPerEvent - 32;
                    if (originalBytes > MaxOutputBytesPerEvent)
                    {
                        text = TruncateUtf8(text, maxEventPayload) + " ...[truncated]";
                        originalBytes = Encoding.UTF8.GetByteCount(text);
                        outputTruncated = true;
                    }

                    var remaining = MaxOutputBytesPerJob - outputBytes;
                    if (remaining <= 0)
                    {
                        outputTruncated = true;
                        if (!truncationNoticeEmitted)
                        {
                            truncationNoticeEmitted = true;
                            onOutput(new PowerShellOutput(
                                ++sequence,
                                "warning",
                                "[output truncated at the 2 MiB per-job limit]"));
                        }
                        return;
                    }

                    var totalLimitTruncated = originalBytes > remaining;
                    if (totalLimitTruncated)
                    {
                        text = TruncateUtf8(text, remaining);
                        originalBytes = Encoding.UTF8.GetByteCount(text);
                        outputTruncated = true;
                    }

                    outputBytes += originalBytes;
                    onOutput(new PowerShellOutput(++sequence, stream, text));

                    if (totalLimitTruncated && !truncationNoticeEmitted)
                    {
                        truncationNoticeEmitted = true;
                        onOutput(new PowerShellOutput(
                            ++sequence,
                            "warning",
                            "[output truncated at the 2 MiB per-job limit]"));
                    }
                }
                catch
                {
                    // A disconnected output consumer must not corrupt the PowerShell runspace.
                }
            }
        }
        try
        {
            await session.CommandGate.WaitAsync(linkedSource.Token).ConfigureAwait(false);
            acquired = true;

            using var powershell = PowerShell.Create();
            powershell.Runspace = session.Runspace;

            var output = new PSDataCollection<PSObject>();
            Attach(output, item => Emit("stdout", item?.ToString() ?? string.Empty));
            Attach(powershell.Streams.Error, item => Emit("stderr", item.ToString()));
            Attach(powershell.Streams.Warning, item => Emit("warning", item.Message));
            Attach(powershell.Streams.Verbose, item => Emit("verbose", item.Message));
            Attach(powershell.Streams.Debug, item => Emit("debug", item.Message));
            Attach(powershell.Streams.Information, item =>
            {
                if (TryReadMcpEvent(item, out var mcpEvent) && mcpEvent is not null)
                {
                    try
                    {
                        onEvent?.Invoke(mcpEvent);
                    }
                    catch (Exception exception)
                    {
                        Emit("error", $"Unable to publish MCP event: {exception.Message}");
                    }
                }
                else
                {
                    Emit("information", item.MessageData?.ToString() ?? string.Empty);
                }
            });
            Attach(powershell.Streams.Progress, item =>
                Emit("progress", $"{item.Activity}: {item.StatusDescription} ({item.PercentComplete}%)"));

            // Clear the previous native exit code so a command cannot report a stale value.
            powershell.AddScript(
                "$global:LASTEXITCODE = $null" + Environment.NewLine + script,
                useLocalScope: false);

            using var registration = linkedSource.Token.Register(
                static state =>
                {
                    var activePowerShell = (PowerShell)state!;
                    try
                    {
                        activePowerShell.Stop();
                    }
                    catch
                    {
                        // Stop may race with pipeline completion or disposal.
                    }
                },
                powershell);

            var input = new PSDataCollection<PSObject>();
            input.Complete();

            await Task.Run(
                () => powershell.Invoke(input, output),
                CancellationToken.None).ConfigureAwait(false);

            hadErrors = powershell.HadErrors;
            nativeExitCode = ReadNativeExitCode(session.Runspace);
        }
        catch (OperationCanceledException)
        {
            error = timeoutSource.IsCancellationRequested && !cancellationToken.IsCancellationRequested
                ? "The command exceeded its execution timeout."
                : "The command was cancelled.";
        }
        catch (Exception exception) when (linkedSource.IsCancellationRequested)
        {
            error = timeoutSource.IsCancellationRequested && !cancellationToken.IsCancellationRequested
                ? $"The command timed out: {exception.Message}"
                : $"The command was cancelled: {exception.Message}";
        }
        catch (Exception exception)
        {
            error = exception.ToString();
            Emit("error", exception.Message);
        }
        finally
        {
            if (acquired)
            {
                session.CommandGate.Release();
            }

            stopwatch.Stop();
        }

        var cancelled = cancellationToken.IsCancellationRequested;
        var timedOut = timeoutSource.IsCancellationRequested && !cancelled;
        var success = error is null && !hadErrors && !cancelled && !timedOut &&
                      (!nativeExitCode.HasValue || nativeExitCode.Value == 0);

        return new ExecutionResult(
            jobId,
            sessionId,
            success,
            hadErrors,
            cancelled,
            timedOut,
            nativeExitCode,
            stopwatch.ElapsedMilliseconds,
            error,
            outputTruncated);
    }

    public async Task<bool> CloseSessionAsync(
        string sessionId,
        CancellationToken cancellationToken = default)
    {
        ObjectDisposedException.ThrowIf(_disposed, this);

        if (!_sessions.TryRemove(sessionId, out var session))
        {
            return false;
        }

        await session.CommandGate.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            session.Runspace.Close();
            session.Runspace.Dispose();
        }
        finally
        {
            session.CommandGate.Release();
            session.CommandGate.Dispose();
        }

        return true;
    }

    private static bool TryReadMcpEvent(
        InformationRecord information,
        out PowerShellEvent? mcpEvent)
    {
        mcpEvent = null;
        if (!information.Tags.Contains(McpEventTag) ||
            information.MessageData is not string json)
        {
            return false;
        }

        try
        {
            using var document = JsonDocument.Parse(json);
            var root = document.RootElement;
            if (root.ValueKind != JsonValueKind.Object ||
                !root.TryGetProperty("source", out var sourceValue) ||
                sourceValue.ValueKind != JsonValueKind.String ||
                !root.TryGetProperty("event_type", out var typeValue) ||
                typeValue.ValueKind != JsonValueKind.String ||
                !root.TryGetProperty("severity", out var severityValue) ||
                severityValue.ValueKind != JsonValueKind.String)
            {
                return false;
            }

            var payload = new Dictionary<string, JsonElement>(StringComparer.Ordinal);
            if (root.TryGetProperty("event_payload", out var payloadValue) &&
                payloadValue.ValueKind == JsonValueKind.Object)
            {
                foreach (var property in payloadValue.EnumerateObject())
                {
                    payload[property.Name] = property.Value.Clone();
                }
            }

            mcpEvent = new PowerShellEvent(
                sourceValue.GetString()!,
                typeValue.GetString()!,
                severityValue.GetString()!,
                payload);
            return true;
        }
        catch (JsonException)
        {
            return false;
        }
    }

    private static string TruncateUtf8(string value, int maximumBytes)
    {
        if (maximumBytes <= 0 || value.Length == 0)
        {
            return string.Empty;
        }

        var low = 0;
        var high = value.Length;
        while (low < high)
        {
            var middle = low + ((high - low + 1) / 2);
            if (Encoding.UTF8.GetByteCount(value.AsSpan(0, middle)) <= maximumBytes)
            {
                low = middle;
            }
            else
            {
                high = middle - 1;
            }
        }

        if (low > 0 && low < value.Length && char.IsHighSurrogate(value[low - 1]))
        {
            low--;
        }

        return value[..low];
    }

    private static int? ReadNativeExitCode(Runspace runspace)
    {
        try
        {
            var value = runspace.SessionStateProxy.GetVariable("LASTEXITCODE");
            if (value is null)
            {
                return null;
            }

            return Convert.ToInt32(value, CultureInfo.InvariantCulture);
        }
        catch
        {
            return null;
        }
    }

    private static void Attach<T>(PSDataCollection<T> collection, Action<T> handler)
        where T : class
    {
        collection.DataAdded += (_, eventArgs) =>
        {
            var index = eventArgs.Index;
            if (index >= 0 && index < collection.Count)
            {
                handler(collection[index]);
            }
        };
    }

    private static SessionInfo ToInfo(SessionEntry entry) =>
        new(entry.SessionId, entry.Name, entry.WorkingDirectory, "idle");

    public void Dispose()
    {
        if (_disposed)
        {
            return;
        }

        _disposed = true;

        foreach (var sessionId in _sessions.Keys)
        {
            if (_sessions.TryRemove(sessionId, out var session))
            {
                try
                {
                    session.Runspace.Close();
                }
                catch
                {
                    // Best-effort shutdown.
                }

                session.Runspace.Dispose();
                session.CommandGate.Dispose();
            }
        }
    }
}
