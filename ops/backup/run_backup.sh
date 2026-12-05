#!/usr/bin/env bash

set -Eeuo pipefail

# Resolve project paths.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/../.." && pwd -P)"
BACKEND_DIR="$REPO_ROOT/backend"
# Run Docker Compose commands from the repository root.
cd "$REPO_ROOT"

BACKUP_RUNNER="$SCRIPT_DIR/backup_codeguard.py"
S3_UPLOADER="$SCRIPT_DIR/upload_to_s3.py"

# Defaults can be overridden through environment variables or CLI flags.
BACKUP_DIR="${CODEGUARD_BACKUP_DIR:-$HOME/CodeGuardBackups}"
RETENTION_DAYS="${CODEGUARD_BACKUP_RETENTION_DAYS:-14}"
AWS_REGION="${AWS_REGION:-ap-south-1}"
UPLOAD_TO_S3=false

usage() {
    cat <<'EOF'
Usage: ./ops/backup/run_backup.sh [options]

Options:
  --upload-to-s3          Upload the newly created backup to S3.
  --backup-dir PATH       Backup destination outside the repository.
  --retention-days DAYS   Local backup retention (default: 14).
  --region REGION         AWS region (default: ap-south-1).
  --help                  Show this help.

EC2 S3 uploads use the instance's default AWS credential chain.
EOF
}

# Parse arguments.
while (($#)); do
    case "$1" in
        --upload-to-s3)
            UPLOAD_TO_S3=true
            shift
            ;;
        --backup-dir)
            [[ $# -ge 2 ]] || {
                echo "ERROR: --backup-dir requires a path." >&2
                exit 2
            }
            BACKUP_DIR="$2"
            shift 2
            ;;
        --retention-days)
            [[ $# -ge 2 ]] || {
                echo "ERROR: --retention-days requires a value." >&2
                exit 2
            }
            RETENTION_DAYS="$2"
            shift 2
            ;;
        --region)
            [[ $# -ge 2 ]] || {
                echo "ERROR: --region requires a value." >&2
                exit 2
            }
            AWS_REGION="$2"
            shift 2
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            echo "ERROR: Unknown argument: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

# Validate configuration.
if [[ ! "$RETENTION_DAYS" =~ ^[1-9][0-9]*$ ]]; then
    echo "ERROR: Retention days must be a positive integer." >&2
    exit 2
fi

if [[ -z "$AWS_REGION" ]]; then
    echo "ERROR: AWS region cannot be empty." >&2
    exit 2
fi

# Create and resolve the backup directory.
mkdir -p -- "$BACKUP_DIR"
BACKUP_DIR="$(cd -- "$BACKUP_DIR" && pwd -P)"

# Backups must never be stored inside the Git repository.
case "$BACKUP_DIR/" in
    "$REPO_ROOT/"*)
        echo "ERROR: Backup directory must be outside the Git repository." >&2
        exit 1
        ;;
esac

# Keep execution logs alongside local backups.
LOG_DIR="$BACKUP_DIR/logs"
mkdir -p -- "$LOG_DIR"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG_FILE="$LOG_DIR/backup-run-$TIMESTAMP.log"

exec > >(tee -a "$LOG_FILE") 2>&1

echo "=========================================="
echo "Starting CodeGuard Linux backup"
echo "=========================================="
echo "Repository: $REPO_ROOT"
echo "Backup directory: $BACKUP_DIR"
echo "Retention: $RETENTION_DAYS days"
echo "AWS region: $AWS_REGION"
echo "S3 upload enabled: $UPLOAD_TO_S3"
echo "Log: $LOG_FILE"

# Verify required commands.
for command in docker uv python3 tee; do
    if ! command -v "$command" >/dev/null 2>&1; then
        echo "ERROR: Required command not found: $command"
        exit 1
    fi
done

# Verify Docker Compose and the Docker engine.
docker compose version
docker info --format 'Docker server version: {{.ServerVersion}}'

# Validate Compose configuration without printing environment values.
docker compose config --quiet

# Ensure the API and PostgreSQL services are running.
RUNNING_SERVICES="$(docker compose ps --services --filter status=running)"

for service in api postgres; do
    if ! grep -Fxq "$service" <<<"$RUNNING_SERVICES"; then
        echo "ERROR: Docker Compose service is not running: $service"
        exit 1
    fi
done

# Verify application health.
docker compose exec -T api python -c \
    "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"

docker compose exec -T postgres sh -c \
    'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

echo "API and PostgreSQL health checks passed."

# Create the local database backup set.
BACKUP_OUTPUT_FILE="$(mktemp)"
trap 'rm -f "$BACKUP_OUTPUT_FILE"' EXIT

echo ""
echo "Creating PostgreSQL and SQLite backups..."

if uv run --project "$BACKEND_DIR" python "$BACKUP_RUNNER" \
    --backup-dir "$BACKUP_DIR" \
    --retention-days "$RETENTION_DAYS" \
    2>&1 | tee "$BACKUP_OUTPUT_FILE"; then
    echo "Local backup process completed."
else
    status=$?
    echo "ERROR: Local backup process failed (exit code $status)."
    exit "$status"
fi

# Extract the exact manifest created by this run.
MANIFEST_PATH="$(
    sed -n 's/^MANIFEST_PATH=//p' "$BACKUP_OUTPUT_FILE" | tail -n 1
)"

if [[ -z "$MANIFEST_PATH" || ! -f "$MANIFEST_PATH" ]]; then
    echo "ERROR: The verified backup manifest was not found."
    exit 1
fi

echo "Verified manifest: $MANIFEST_PATH"

# Upload using the EC2 instance-role credential chain when requested.
if [[ "$UPLOAD_TO_S3" == "true" ]]; then
    echo ""
    echo "Starting S3 upload using default AWS credentials..."

    uv run --project "$BACKEND_DIR" python "$S3_UPLOADER" \
        --backup-dir "$BACKUP_DIR" \
        --manifest "$MANIFEST_PATH" \
        --use-default-credentials \
        --region "$AWS_REGION"

    echo ""
    echo "SUCCESS: Local backup and S3 verification completed."
else
    echo ""
    echo "SUCCESS: Local backup completed."
    echo "S3 upload skipped. Pass --upload-to-s3 to enable it."
fi

echo "Backup run finished."
