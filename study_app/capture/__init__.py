"""Everything that observes what happened during a study part or a break."""
from ..cycles import active_segments
from ..merge import merge_all, merge_cmds, merge_wins
from .commands import collect_commands
from .windows import collect_windows


def capture_segments(segments):
    """Commands and windows of a study part made of one or more active intervals
    (a paused part has several). Each is None when every interval failed."""
    cmds = merge_all([collect_commands(a, b) for a, b in segments], merge_cmds)
    wins = merge_all([collect_windows(a, b) for a, b in segments], merge_wins)
    return cmds, wins


def capture_cycle(c, upto, cap_sec=None):
    return capture_segments(active_segments(c, upto, cap_sec))
