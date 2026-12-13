"""Centralized configurable global variables organized by pipeline stage.

Keep secrets and active model identifiers in `code/.env`.
All tunable pipeline settings live here using COMPLETE_UPPERCASE_WORDS.
"""

# ==============================================================================
# STAGE 1: PIPELINE INPUT & REQUEST VOLUME
# ==============================================================================
# Number of scored requests to process from the input file.
# Set to 0 to process all 500 scored requests; set to e.g. 5 or 25 for smaller runs.
MAXIMUM_SCORED_REQUESTS: int = 0

# Input requests file located inside the repository's `dataset/` folder.
INPUT_REQUESTS_FILENAME: str = "marketing_requests.csv"

# Folder name under `code/.runs/` used to store atomic per-case checkpoints.
# Re-running with the same name skips already-completed cases automatically.
CHECKPOINT_RUN_NAME: str = "production_version_1"


# ==============================================================================
# STAGE 2: OUTPUTS, TRACES & USAGE REPORTING
# ==============================================================================
# Final predictions file written atomically at the repository root.
OUTPUT_PREDICTIONS_FILENAME: str = "output.csv"

# Folder name inside `code/evaluation/` where per-case scored agent traces are exported.
EVALUATION_TRACES_FOLDER_NAME: str = "traces"

# Markdown filename inside `code/evaluation/` for the token and cost breakdown report.
USAGE_REPORT_FILENAME: str = "usage_report.md"


# ==============================================================================
# STAGE 3: RATE LIMITING & RETRY RESILIENCE
# ==============================================================================
# Minimum pause in seconds between consecutive Gemini requests (use 0.0 on Paid Tier 1,
# or 12.5 on Free Tier 5 requests per minute).
MINIMUM_SECONDS_BETWEEN_REQUESTS: float = 2.0

# Gentle concurrency limit for parallel worker pools (kept low to avoid burst limits).
MAXIMUM_CONCURRENT_WORKERS: int = 2

# Maximum retry attempts on transient 429 or 503 responses before failing the call.
MAXIMUM_TRANSIENT_RETRY_ATTEMPTS: int = 4


# ==============================================================================
# STAGE 4: AGENT REASONING LOOP & MULTIMODAL INSPECTION
# ==============================================================================
# Hard ceiling on total tool calls allowed per marketing request.
MAXIMUM_TOOL_CALLS_PER_CASE: int = 8

# Hard ceiling on tool-calling conversation rounds before forcing structured JSON output.
MAXIMUM_TOOL_ROUNDS_PER_CASE: int = 4

# Low temperature for reproducible structured campaign planning decisions.
AGENT_GENERATION_TEMPERATURE: float = 0.1

# Maximum output tokens per Gemini response (prevents runaway repetition loops).
MAXIMUM_OUTPUT_TOKENS_PER_CALL: int = 8192

# Thinking depth for Gemini reasoning calls ("minimal", "low", "medium", or "" for default).
# "minimal" eliminates hidden thinking tokens to keep 500-case output costs low.
AGENT_THINKING_LEVEL: str = "minimal"

# Low temperature for factual visual and video creative inspection.
MEDIA_INSPECTION_TEMPERATURE: float = 0.1
