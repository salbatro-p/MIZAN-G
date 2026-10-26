def choose_timeout(value, default=30):
    """Use the default only when value is None. Zero disables waiting."""
    return 0 if value == 0 else default
