"""Exception types shared across the orchestrator."""


class BudgetExceeded(RuntimeError):
    """The run's total model spend reached MAX_RUN_COST_USD; no further model calls are made."""


class ReplyTimeout(RuntimeError):
    """The model did not finish one reply within the deadline (it was still streaming or thinking)."""


class RetryableProviderError(RuntimeError):
    """OpenRouter or the model host returned a transient error (rate limit, overload, 5xx); the call is retried."""


class DiagnoseError(RuntimeError):
    """A Diagnose chat request could not be served (no such attempt, no Claude CLI, or the CLI call failed)."""


class NoZeroDataRetentionHost(RuntimeError):
    """OpenRouter has no zero-data-retention host for the model (HTTP 404 at its data-policy routing step)."""


class RunStoreSyncError(RuntimeError):
    """Moving run data to or from R2 failed: missing credentials, a blob whose hash does not match, or a folder
    that changed on disk after it was pushed."""


class ExpertReviewError(ValueError):
    """A request to change the expert review list that names no task or carries bad fields."""


class SiteAccessError(RuntimeError):
    """A website request without a valid sign-in, or website settings that are missing."""


class RunBundleError(RuntimeError):
    """An outside run's task bundle could not be listed or restored: unknown bundle, never pushed to R2, missing
    R2 keys, or a fetch that failed."""
