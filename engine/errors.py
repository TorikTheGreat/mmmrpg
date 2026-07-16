class ContentError(Exception):
    """Error in campaign or origin content.

    Carries a message aimed at the content author (which file, which field,
    what is wrong), not a stack trace. The loader validates on load and
    raises one of these instead of blowing up later.
    """
