
BOT_TYPE_LEX = 'LEX'
BOT_TYPE_AI = 'AI'

MESSAGE_INIT_CONVERSATION = """¡Hola! Soy Facilito, el Bot de OSINERGMIN, y estoy aquí para brindarte información sobre establecimientos y precios de hidrocarburos, así como información general de OSINERGMIN 😊.

Por favor, menciona el tipo de combustible de tu preferencia:
A) Regular  
B) Premium  
C) GNV Licuefactado  
D) GNV Comprimido  
E) GLP  
F) Diesel  
G) G84  

Puedes interactuar conmigo a través de opciones o mediante lenguaje natural (también puedes enviarnos un mensaje de audio)🤓"""

KIND_FUEL_TYPES = {
    "a": ["a", "opcion a", "opción a", "regular"],
    "b": ["b", "opcion b", "opción b", "premium"],
    "c": ["c", "opcion c", "opción c", "gnv licuefactado", "gnv l", "gnv-l", "gnvl"],
    "d": ["d", "opcion d", "opción d", "gnv comprimido", "gnv c", "gnv-c", "gnvc"],
    "e": ["e", "opcion e", "opción e", "glp"],
    "f": ["f", "opcion f", "opción f", "diesel"],
    "g": ["g", "opcion g", "opción g", "g-84", "g84", "g 84"]
}

MAP_KIND_FUEL_TYPES = {
    'a': 'a', 'opcion a': 'a', 'regular': 'a', 
    'b': 'b', 'opcion b': 'b', 'premium': 'b', 
    'c': 'c', 'opcion c': 'c', 'gnv licuefactado': 'c', 'gnv l': 'c', 'gnv-l': 'c', 'gnvl': 'c', 
    'd': 'd', 'opcion d': 'd', 'gnv comprimido': 'd', 'gnv c': 'd', 'gnv-c': 'd', 'gnvc': 'd', 
    'e': 'e', 'opcion e': 'e', 'glp': 'e', 
    'f': 'f', 'opcion f': 'f', 'diesel': 'f', 
    'g': 'g', 'opcion g': 'g', 'g-84': 'g', 'g84': 'g', 'g 84': 'g'
}