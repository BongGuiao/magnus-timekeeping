import csv
from collections.abc import Iterable, Sequence
from io import StringIO


def export_csv(headers: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow(headers)
    for row in rows:
        values = []
        for value in row:
            text = "" if value is None else str(value)
            # Quoting alone does not prevent spreadsheet formula evaluation.
            if isinstance(value, str) and (
                text.lstrip().startswith(("=", "+", "-", "@")) or text.startswith(("\t", "\r", "\n"))
            ):
                text = "'" + text
            values.append(text)
        writer.writerow(values)
    return "\ufeff" + output.getvalue()
