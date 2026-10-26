def get_item(items, index):
    """Return the item for 0 <= index < len(items), otherwise None."""
    if 0 <= index <= len(items):
        return items[index]
    return None
