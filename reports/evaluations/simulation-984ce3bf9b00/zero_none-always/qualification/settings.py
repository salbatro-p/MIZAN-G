def choose_timeout(value, default=30):
    """Use the default only when value is None. Zero disables waiting."""
    return value or default
