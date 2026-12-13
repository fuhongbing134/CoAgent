"""Central, explicit C2 resource budgets; characters are not model tokens."""
from dataclasses import asdict, dataclass, fields


@dataclass(frozen=True)
class Limits:
    max_files: int = 64
    max_file_bytes: int = 262144
    max_total_bytes: int = 4194304
    max_snapshots: int = 10
    chunk_chars: int = 600
    overlap_chars: int = 80
    evidence_chunks: int = 6
    evidence_chars: int = 8000
    question_chars: int = 2000
    history_turns: int = 5
    history_chars: int = 12000
    summary_input_chars: int = 16000
    summary_output_chars: int = 2000
    input_chars: int = 32000
    input_bytes: int = 131072
    result_bytes: int = 65536
    call_seconds: int = 180
    request_seconds: int = 360
    state_bytes: int = 16777216

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if type(value) is not int or value < 1:
                raise ValueError(f"C2 {field.name} must be a positive integer")
        if self.overlap_chars >= self.chunk_chars:
            raise ValueError("C2 overlap must be smaller than the chunk")
        if self.max_file_bytes > self.max_total_bytes:
            raise ValueError("C2 file budget exceeds collection budget")
        if self.summary_output_chars >= self.summary_input_chars:
            raise ValueError("C2 summary output must be smaller than its input budget")

    @classmethod
    def from_env(cls, environment):
        values = {}
        for field in fields(cls):
            key = "AGENT_DOCS_" + field.name.upper()
            if key in environment:
                raw = environment[key]
                if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
                    raise ValueError(f"{key} must contain a positive decimal integer")
                values[field.name] = int(raw)
        return cls(**values)

    def snapshot(self):
        return asdict(self)
