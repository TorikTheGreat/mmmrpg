class ContentError(Exception):
    """Error en el contenido de campaña u origen.

    Lleva un mensaje legible para el diseñador (qué archivo, qué campo,
    qué está mal), no un stacktrace. El loader (§Hito 1) valida al cargar
    y falla con uno de estos en vez de reventar más adelante.
    """
