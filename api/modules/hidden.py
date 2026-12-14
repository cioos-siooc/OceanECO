"""Gliders, Argo floats and cast missions hidden from visitors in the admin
dashboard (the admin_hidden table, written by modules/admin.py)."""

# kind -> what the admin dashboard calls one item
HIDE_KINDS = {"glider": "Glider deployment", "argo": "Argo float", "cast_mission": "Cast mission"}


def visible_sql(kind: str, column: str) -> str:
    """SQL true for rows whose `column` (that kind's item id) isn't hidden."""
    assert kind in HIDE_KINDS
    return f"{column} NOT IN (SELECT item_id FROM admin_hidden FINAL WHERE kind = '{kind}' AND hidden)"
