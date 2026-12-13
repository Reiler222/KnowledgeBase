"""Presupuestos y continuación para consultas de la CLI."""

from records import KBError


def apply_budget(config, args):
    settings = config["retrieval"]
    for key, default in (("limit", settings["max_documents"]), ("max_chars", settings["max_chars"])):
        value = getattr(args, key)
        if value is None:
            setattr(args, key, default)
        elif value > default and not settings["allow_explicit_override"]:
            raise KBError("La configuración no permite ampliar el presupuesto.")


def detail_page(text, offset, max_chars, reference=""):
    if offset < 0 or offset >= len(text):
        raise KBError("El desplazamiento queda fuera de este contenido.")
    remaining = text[offset:]
    if len(remaining) <= max_chars:
        return (remaining + "\n")[:max_chars]
    label = f"{reference} " if reference else ""
    room = max_chars - len(f"\n[{label}+{offset + max_chars}]\n")
    if room > 0:
        return remaining[:room] + f"\n[{label}+{offset + room}]\n"
    return "…"


def rows_page(rows, offset, limit, max_chars):
    if offset < 0 or (offset and offset >= len(rows)):
        raise KBError("El desplazamiento queda fuera de la lista.")
    shown = []
    spent = 0
    for index, row in enumerate(rows[offset:offset + limit], offset):
        more = index + 1 < len(rows)
        notice = f"… Siguiente página: --offset {index + 1}\n" if more else ""
        room = max_chars - spent - len(notice) - 1
        if len(row) <= room:
            shown.append(row + "\n")
            spent += len(shown[-1])
            continue
        if not shown and room >= 2:
            return row[:room - 1].rstrip() + "…\n" + notice
        break
    if not shown and offset < len(rows):
        return "…"
    next_index = offset + len(shown)
    if next_index < len(rows):
        notice = f"… Siguiente página: --offset {next_index}\n"
        shown.append(notice if len(notice) <= max_chars - spent else "…")
    return "".join(shown)[:max_chars]
