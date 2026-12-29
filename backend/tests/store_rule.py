"""What the Bash store-file rule (core/security_hooks ``_store_file_plan``) sees destroyed, for
the test files that hold parts of that rule."""
from core import security_hooks as sh


def destroys_a_store(command: str) -> bool:
    return any(sh._store_segment_targets(sh._command_words(seg))
               for seg, _cur in sh._segments_with_dirs(command) or ())
