using System.Collections.Concurrent;
using System.Text.Json;
using WindowsPowerShellMcp.Worker;
using Xunit;

namespace PowerShellWorker.Tests;

public sealed class RunspaceSessionManagerTests
{
    [Fact]
    public async Task VariablesPersistBetweenCommandsInSameSession()
    {
        using var manager = new RunspaceSessionManager();
        var session = manager.CreateSession("persistence");
        var firstOutput = new ConcurrentQueue<string>();
        var secondOutput = new ConcurrentQueue<string>();

        var first = await manager.ExecuteAsync(
            session.SessionId,
            "job_1",
            "$global:bridge_test_value = 41",
            10_000,
            item => firstOutput.Enqueue(item.Text));

        var second = await manager.ExecuteAsync(
            session.SessionId,
            "job_2",
            "$global:bridge_test_value + 1",
            10_000,
            item => secondOutput.Enqueue(item.Text));

        Assert.True(first.Success, first.Error);
        Assert.True(second.Success, second.Error);
        Assert.Contains("42", secondOutput);
    }

    [Fact]
    public async Task WorkingDirectoryPersistsBetweenCommands()
    {
        using var manager = new RunspaceSessionManager();
        var temporaryDirectory = Directory.CreateTempSubdirectory("ps-mcp-");
        try
        {
            var session = manager.CreateSession("working-directory");
            var output = new ConcurrentQueue<string>();

            var result = await manager.ExecuteAsync(
                session.SessionId,
                "job_location",
                $"Set-Location -LiteralPath '{temporaryDirectory.FullName.Replace("'", "''")}'",
                10_000);

            var readLocation = await manager.ExecuteAsync(
                session.SessionId,
                "job_location_read",
                "(Get-Location).Path",
                10_000,
                item => output.Enqueue(item.Text));

            Assert.True(result.Success, result.Error);
            Assert.True(readLocation.Success, readLocation.Error);
            Assert.Contains(output, value =>
                string.Equals(value.Trim(), temporaryDirectory.FullName,
                    StringComparison.OrdinalIgnoreCase));
        }
        finally
        {
            temporaryDirectory.Delete(recursive: true);
        }
    }

    [Fact]
    public async Task NonTerminatingErrorsAreCapturedAndReported()
    {
        using var manager = new RunspaceSessionManager();
        var session = manager.CreateSession("errors");
        var errors = new ConcurrentQueue<string>();

        var result = await manager.ExecuteAsync(
            session.SessionId,
            "job_error",
            "Write-Error 'expected test error' -ErrorAction Continue",
            10_000,
            item =>
            {
                if (item.Stream == "stderr")
                {
                    errors.Enqueue(item.Text);
                }
            });

        Assert.False(result.Success);
        Assert.True(result.HadErrors);
        Assert.Contains(errors, value => value.Contains(
            "expected test error", StringComparison.OrdinalIgnoreCase));
    }

    [Fact]
    public async Task CancellationStopsLongRunningCommandAndKeepsSessionUsable()
    {
        using var manager = new RunspaceSessionManager();
        var session = manager.CreateSession("cancellation");
        using var cancellation = new CancellationTokenSource(TimeSpan.FromMilliseconds(300));

        var result = await manager.ExecuteAsync(
            session.SessionId,
            "job_sleep",
            "Start-Sleep -Seconds 20",
            30_000,
            cancellationToken: cancellation.Token);

        Assert.True(result.Cancelled);
        Assert.False(result.Success);

        var output = new ConcurrentQueue<string>();
        var followUp = await manager.ExecuteAsync(
            session.SessionId,
            "job_after_cancel",
            "'session-alive'",
            10_000,
            item => output.Enqueue(item.Text));

        Assert.True(followUp.Success, followUp.Error);
        Assert.Contains("session-alive", output);
    }

    [Fact]
    public async Task SeparateSessionsCanRunIndependently()
    {
        using var manager = new RunspaceSessionManager();
        var first = manager.CreateSession("first");
        var second = manager.CreateSession("second");

        var firstOutput = new ConcurrentQueue<string>();
        var secondOutput = new ConcurrentQueue<string>();

        var results = await Task.WhenAll(
            manager.ExecuteAsync(first.SessionId, "job_a", "'alpha'", 10_000,
                item => firstOutput.Enqueue(item.Text)),
            manager.ExecuteAsync(second.SessionId, "job_b", "'beta'", 10_000,
                item => secondOutput.Enqueue(item.Text)));

        Assert.All(results, result => Assert.True(result.Success, result.Error));
        Assert.Contains("alpha", firstOutput);
        Assert.Contains("beta", secondOutput);
    }

    [Fact]
    public async Task SendMcpEventPublishesStructuredEventFromPersistentSession()
    {
        using var manager = new RunspaceSessionManager();
        var session = manager.CreateSession("event-publishing");
        PowerShellEvent? received = null;

        var result = await manager.ExecuteAsync(
            session.SessionId,
            "job_event",
            "Send-McpEvent -Source 'manual-test' -EventType 'task.completed' -Severity success -Payload @{ value = 42; ok = $true }",
            10_000,
            onEvent: item => received = item);

        Assert.True(result.Success, result.Error);
        Assert.NotNull(received);
        Assert.Equal("manual-test", received!.Source);
        Assert.Equal("task.completed", received.EventType);
        Assert.Equal("success", received.Severity);
        Assert.Equal(42, received.EventPayload["value"].GetInt32());
        Assert.True(received.EventPayload["ok"].GetBoolean());
    }

    [Fact]
    public async Task PowerShellOutputIsTruncatedAtPerJobLimit()
    {
        using var manager = new RunspaceSessionManager();
        var session = manager.CreateSession("output-limit");
        var totalBytes = 0;

        var result = await manager.ExecuteAsync(
            session.SessionId,
            "job_large_output",
            "1..40 | ForEach-Object { Write-Output ('x' * 60000) }",
            30_000,
            onOutput: item => totalBytes += System.Text.Encoding.UTF8.GetByteCount(item.Text));

        Assert.True(result.Success, result.Error);
        Assert.True(result.OutputTruncated);
        Assert.True(totalBytes < 2 * 1024 * 1024 + 256);
    }
}
