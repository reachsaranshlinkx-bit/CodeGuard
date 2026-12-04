
param(
    [switch]$UploadToS3
)

$ErrorActionPreference = "Stop"

$RepoRoot = (Resolve-Path (
    Join-Path $PSScriptRoot "..\.."
)).Path

$BackupRoot = Join-Path $env:USERPROFILE "CodeGuardBackups"
$LogDirectory = Join-Path $BackupRoot "logs"

New-Item -ItemType Directory -Force -Path $LogDirectory |
    Out-Null

$Timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$LogPath = Join-Path $LogDirectory "backup-run-$Timestamp.log"

$ExitCode = 0
$TranscriptStarted = $false

try {
    Start-Transcript -Path $LogPath -Force | Out-Null
    $TranscriptStarted = $true

    Set-Location $RepoRoot

    Write-Host "Starting CodeGuard database backup."
    Write-Host "Repository: $RepoRoot"
    Write-Host "Backup directory: $BackupRoot"

    # 1. Verify Docker engine.
    docker info --format '{{.ServerVersion}}'

    if ($LASTEXITCODE -ne 0) {
        throw "Docker engine is unavailable. Start Docker Desktop."
    }

    # 2. Verify API and PostgreSQL containers.
    $RunningServices = @(
        docker compose ps --services --filter "status=running"
    )

    if ($LASTEXITCODE -ne 0) {
        throw "Could not inspect Docker Compose services."
    }

    if (
        $RunningServices -notcontains "api" -or
        $RunningServices -notcontains "postgres"
    ) {
        throw "CodeGuard API and PostgreSQL must both be running."
    }

    # 3. Create local PostgreSQL and SQLite backups.
    $Runner = Join-Path $RepoRoot "ops\backup\backup_codeguard.py"
    $Backend = Join-Path $RepoRoot "backend"

    $BackupOutput = @(
        & uv run --project $Backend python $Runner `
            --backup-dir $BackupRoot `
            --retention-days 14 2>&1
    )

    $BackupExitCode = $LASTEXITCODE

    $BackupOutput | ForEach-Object {
        Write-Host "$_"
    }

    if ($BackupExitCode -ne 0) {
        throw "CodeGuard backup runner failed with exit code $BackupExitCode."
    }

    # 4. Extract the exact manifest created by this run.
    $ManifestLine = $BackupOutput |
        ForEach-Object { "$_" } |
        Where-Object { $_ -match '^MANIFEST_PATH=' } |
        Select-Object -Last 1

    if (-not $ManifestLine) {
        throw "Backup runner did not return MANIFEST_PATH."
    }

    $ManifestPath = $ManifestLine.Substring(
        "MANIFEST_PATH=".Length
    ).Trim()

    if (-not (
        Test-Path -LiteralPath $ManifestPath -PathType Leaf
    )) {
        throw "Backup manifest was not found: $ManifestPath"
    }

    Write-Host "Verified manifest: $ManifestPath" `
        -ForegroundColor Green

    # 5. Upload to S3 only when explicitly requested.
    if ($UploadToS3) {
        Write-Host "Starting S3 backup upload."

        $Uploader = Join-Path $RepoRoot "ops\backup\upload_to_s3.py"

        & uv run --project $Backend python $Uploader `
            --backup-dir $BackupRoot `
            --manifest $ManifestPath

        if ($LASTEXITCODE -ne 0) {
            throw "S3 backup upload failed."
        }

        Write-Host "SUCCESS: Local backup and S3 upload completed." `
            -ForegroundColor Green
    }
    else {
        Write-Host "SUCCESS: Local backup completed." `
            -ForegroundColor Green

        Write-Host "S3 upload skipped. Use -UploadToS3 to enable it." `
            -ForegroundColor Yellow
    }
}
catch {
    $ExitCode = 1

    Write-Host "BACKUP FAILED: $($_.Exception.Message)" `
        -ForegroundColor Red
}
finally {
    if ($TranscriptStarted) {
        Stop-Transcript | Out-Null
    }
}

exit $ExitCode
