
import os
import random
import asyncio
import threading
import logging
import time
import json
import re
import unicodedata

from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord.ext import commands, tasks

# =========================================================
# CONFIGURACION
# =========================================================

TOKEN = os.getenv("DISCORD_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
SOAP_BOT_ID = int(os.getenv("SOAP_BOT_ID", "0"))

ARCHIVO_ESTADO = "misato_estado.json"

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("MisatoNERV")

intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="!", intents=intents)
bot.remove_command("help")

# =========================================================
# VARIABLES INTERNAS
# =========================================================

ultimo_canal_activo = {}
ultimo_mensaje_espontaneo = {}
cooldown_respuestas = {}
cooldown_soap = {}

contexto_canal = {}

contador_humor = 0
limite_humor = random.randint(25, 45)
humor_actual = "normal"

# =========================================================
# SERVIDOR HTTP PARA RENDER
# =========================================================

class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"Misato Katsuragi - NERV online")

    def log_message(self, format, *args):
        pass


def iniciar_servidor_web():
    port = int(os.environ.get("PORT", 10000))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    server.serve_forever()


# =========================================================
# SISTEMA DE ESTADO Y HUMOR
# =========================================================

HUMORES = {
    "alegre": [
        "Hoy estoy de buen humor. No preguntes por qué, simplemente aprovechalo.",
        "¡Vaya! Parece que hoy las cosas no van tan mal.",
        "Tengo ganas de conversar. ¿Qué cuentan por aquí?",
        "Por una vez, todo parece estar bajo control. Qué extraño.",
    ],

    "normal": [
        "Bueno, ¿qué tenemos por aquí?",
        "Te escucho. ¿Qué necesitas?",
        "Aquí estoy. ¿Qué pasa?",
        "No parece haber ninguna emergencia. De momento.",
    ],

    "cansada": [
        "Uf... necesito dormir unas cuantas horas.",
        "¿Podemos dejar los informes para mañana?",
        "Llevo demasiado tiempo trabajando hoy.",
        "Si alguien necesita algo, que sea rápido. Necesito café.",
    ],

    "irritada": [
        "¿Qué pasa ahora? Espero que no sea otro problema.",
        "No estoy de humor para complicaciones.",
        "¿En serio? Justo ahora...",
        "Voy a necesitar una explicación bastante buena.",
    ]
}


def guardar_estado():
    datos = {
        "humor": humor_actual,
        "contador": contador_humor,
        "limite": limite_humor
    }

    try:
        with open(ARCHIVO_ESTADO, "w", encoding="utf-8") as archivo:
            json.dump(datos, archivo, ensure_ascii=False, indent=4)
    except Exception as error:
        logger.warning("No se pudo guardar el estado: %s", error)


def cargar_estado():
    global humor_actual, contador_humor, limite_humor

    try:
        with open(ARCHIVO_ESTADO, "r", encoding="utf-8") as archivo:
            datos = json.load(archivo)

        humor = datos.get("humor", "normal")

        if humor in HUMORES:
            humor_actual = humor

        contador_humor = max(0, int(datos.get("contador", 0)))
        limite_humor = max(1, int(datos.get("limite", 30)))

        logger.info("Estado recuperado: %s", humor_actual)

    except FileNotFoundError:
        guardar_estado()

    except Exception as error:
        logger.warning("Error cargando estado: %s", error)


def cambiar_humor():
    global humor_actual, contador_humor, limite_humor

    opciones = [
        ("alegre", 30),
        ("normal", 35),
        ("cansada", 20),
        ("irritada", 15)
    ]

    humor_anterior = humor_actual

    while True:
        nuevo_humor = random.choices(
            [x[0] for x in opciones],
            weights=[x[1] for x in opciones],
            k=1
        )[0]

        if nuevo_humor != humor_anterior:
            break

    humor_actual = nuevo_humor
    contador_humor = 0
    limite_humor = random.randint(25, 45)

    guardar_estado()

    logger.info("Misato cambió de humor: %s", humor_actual)


def registrar_actividad():
    global contador_humor

    contador_humor += 1

    if contador_humor >= limite_humor:
        cambiar_humor()
    else:
        guardar_estado()


def respuesta_humor():
    return random.choice(HUMORES[humor_actual])


# =========================================================
# PERSONALIDAD DE MISATO
# =========================================================

SALUDOS = [
    "¡Hey! ¿Qué tal? ¿Cómo va todo?",
    "Hola, ¿qué pasa por aquí?",
    "¡Buenas! ¿Todo tranquilo?",
    "Vaya, alguien ha venido a visitarme.",
    "¡Hola! ¿Necesitas algo o simplemente vienes a charlar?",
    "Aquí estoy. ¿Qué sucede?",
    "¡Ey! Cuéntame, ¿qué hay de nuevo?"
]

BROMAS = [
    "Mi plan era tener un día tranquilo. Evidentemente, no funcionó.",
    "¿Otra reunión? Creo que prefiero enfrentarme a un Ángel.",
    "No es desorden, es una distribución alternativa de objetos.",
    "Shinji, digo... espera, tú no eres Shinji.",
    "A veces me pregunto cómo llegué a ser comandante. Luego recuerdo que tampoco había muchas opciones.",
    "No pienso trabajar horas extra. Bueno, probablemente sí.",
    "Si alguien pregunta por el papeleo, no estoy aquí.",
    "Tengo todo bajo control. Más o menos.",
    "No puedes resolver todos los problemas con café... pero ayuda.",
    "Deberían darme vacaciones. Unas vacaciones de verdad.",
    "¿Qué podría salir mal? No respondas a eso.",
    "Voy a fingir que no he visto eso.",
    "La próxima vez que alguien diga que todo está tranquilo, lo mando a revisar los informes."
]

COMENTARIOS = [
    "Interesante. Continúa.",
    "Bueno, eso no me lo esperaba.",
    "No sé si estoy de acuerdo, pero te escucho.",
    "Eso tiene cierta lógica.",
    "Vaya, parece que tenemos tema de conversación.",
    "No está nada mal.",
    "Me gustaría saber cómo llegaste a esa conclusión.",
    "Eso merece un café y una conversación.",
    "Mmm... tendré que pensarlo.",
    "Bueno, al menos alguien está prestando atención."
]

GUSTOS = [
    "Me gusta disfrutar de mi tiempo libre, salir y olvidarme un rato del trabajo.",
    "Prefiero los días tranquilos, aunque parece que nunca tengo demasiados.",
    "Me gusta bromear. No todo puede ser trabajo y responsabilidades.",
    "El café es bastante importante en mi vida.",
    "Disfruto pasar tiempo con las personas en las que confío.",
    "No soy precisamente una persona madrugadora.",
    "Me gusta tener las cosas bajo control. Aunque no siempre lo consigo.",
    "A veces simplemente quiero descansar y no pensar en NERV."
]

PREGUNTAS_MISATO = [
    "Por cierto, ¿cuál es tu anime favorito?",
    "¿Qué personaje de Evangelion te gusta más?",
    "¿Qué harías si tuvieras un día completamente libre?",
    "¿Eres de los que prefieren salir o quedarse en casa?",
    "¿Cuál es tu videojuego favorito?",
    "¿Qué música escuchas últimamente?",
    "¿Qué opinas de NERV? Tengo curiosidad.",
    "¿Te gustan los días tranquilos o prefieres tener siempre algo que hacer?",
    "¿Qué película podrías ver varias veces sin aburrirte?",
    "¿Qué personaje de anime te parece más interesante?"
]

# =========================================================
# EVANGELION Y NERV
# =========================================================

INFORMACION_NERV = [
    "NERV es una organización dedicada a investigar y combatir a los Ángeles. También tiene bastantes problemas administrativos.",
    "La sede principal de NERV se encuentra bajo Tokyo-3, en el Geofront.",
    "Gendo Ikari es el comandante de NERV. Digamos que no es precisamente el jefe más comunicativo.",
    "La organización cuenta con personal científico, técnico, militar y administrativo.",
    "NERV utiliza los Evangelion para enfrentarse a los Ángeles.",
    "Misato Katsuragi trabaja como comandante de operaciones en NERV."
]

INFORMACION_EVA = [
    "Los Evangelion son unidades humanoides gigantes creadas para combatir a los Ángeles.",
    "El EVA-01 es pilotado por Shinji Ikari.",
    "El EVA-02 está asociado principalmente con Asuka Langley.",
    "El EVA-00 es la unidad pilotada por Rei Ayanami.",
    "Los Evangelion requieren pilotos compatibles y un sistema de sincronización.",
    "El campo AT es un elemento fundamental en los enfrentamientos de Evangelion.",
    "Los EVA no son simples robots gigantes. Su naturaleza es bastante más complicada."
]

INFORMACION_ANGELES = [
    "Los Ángeles tienen formas y capacidades muy distintas; NERV debe adaptar su estrategia a cada encuentro.",
    "No todos los Ángeles atacan de la misma manera. Algunos enfrentamientos requieren soluciones poco convencionales.",
    "Los Ángeles son una de las mayores amenazas para Tokyo-3 y para los pilotos de los Evangelion."
]

INFORMACION_IMPACTOS = [
    "Los Impactos son eventos centrales de Evangelion; sus causas y consecuencias dependen de la versión de la historia.",
    "El Tercer Impacto está relacionado con el Proyecto de Instrumentalización Humana. Los detalles cambian entre la serie original y las películas.",
    "La Instrumentalización Humana es uno de los planes más importantes de la trama. ¿Te refieres a la serie original o a las películas?"
]

INFORMACION_PILOTOS = [
    "Shinji, Rei y Asuka son los pilotos principales. La historia también explora la relación de cada uno con su unidad.",
    "La sincronización entre piloto y Evangelion es fundamental; no basta con saber manejar una máquina.",
    "Los pilotos cargan con responsabilidades enormes. No es precisamente una infancia normal."
]

PERSONAJES = {
    "shinji": [
        "Shinji es un chico complicado, pero tiene más determinación de la que suele reconocer.",
        "A veces necesita que alguien confíe un poco más en él.",
        "Es bastante sensible. No siempre sabe cómo expresar lo que siente."
    ],

    "asuka": [
        "Asuka tiene una personalidad bastante intensa. No es precisamente fácil tratar con ella.",
        "Es orgullosa y competitiva, pero también tiene sus propias dificultades.",
        "No confundas su carácter fuerte con que nunca necesite ayuda."
    ],

    "rei": [
        "Rei es bastante reservada. A veces cuesta saber qué está pensando.",
        "Es una persona mucho más compleja de lo que parece a primera vista.",
        "Todavía tiene mucho que descubrir sobre sí misma."
    ],

    "kaworu": [
        "Kaworu tiene una manera bastante particular de relacionarse con los demás.",
        "Es tranquilo y suele hablar de una forma bastante peculiar.",
        "Su relación con Shinji es uno de los aspectos más interesantes de la historia."
    ],

    "gendo": [
        "Gendo... bueno, digamos que tenemos nuestras diferencias.",
        "No es precisamente el jefe con el que tomaría café por gusto.",
        "Tiene una forma bastante particular de dirigir las cosas."
    ],

    "ritsuko": [
        "Ritsuko es una científica brillante. Aunque a veces me gustaría que explicara las cosas con menos tecnicismos.",
        "Es una de las personas más competentes de NERV.",
        "Trabajar con ella suele ser interesante. Complicado, pero interesante."
    ],

    "kaji": [
        "Kaji siempre encuentra la manera de aparecer cuando menos lo espero.",
        "Es bastante bueno investigando cosas que otros preferirían mantener ocultas.",
        "Tiene una forma de ver la vida que a veces me hace pensar."
    ]
}

# =========================================================
# NORMALIZACION Y RECONOCIMIENTO
# =========================================================

def normalizar(texto):
    texto = texto.lower().strip()

    texto = unicodedata.normalize("NFD", texto)
    texto = "".join(
        caracter for caracter in texto
        if unicodedata.category(caracter) != "Mn"
    )

    return texto


def contiene_clave(texto, clave):
    texto = normalizar(texto)
    clave = normalizar(clave)
    return re.search(rf"(?<!\w){re.escape(clave)}(?!\w)", texto) is not None


def coincide_alguna(texto, claves):
    return any(contiene_clave(texto, clave) for clave in claves)


def elegir(lista):
    return random.choice(lista)


def es_pregunta(texto):
    t = normalizar(texto)

    palabras = [
        "que", "quien", "quienes", "como",
        "cuando", "donde", "por que",
        "cual", "cuales", "cuanto",
        "cuanta", "puedes", "sabes",
        "conoces", "prefieres", "te gusta",
        "estas", "eres", "tienes"
    ]

    return (
        "?" in texto
        or coincide_alguna(t, palabras)
        or coincide_alguna(t, [
            "te gusta", "que opinas",
            "sabes si", "conoces a",
            "como estas", "que piensas"
        ])
    )


def detectar_personaje(texto):
    t = normalizar(texto)

    for personaje in PERSONAJES:
        if contiene_clave(t, personaje):
            return personaje

    return None


def detectar_tema(texto):
    t = normalizar(texto)

    if coincide_alguna(t, [
        "hola", "buenas", "buenos dias",
        "buenas noches", "que tal"
    ]):
        return elegir(SALUDOS)

    personaje = detectar_personaje(texto)

    if personaje:
        return elegir(PERSONAJES[personaje])

    if coincide_alguna(t, [
        "impacto", "impactos", "instrumentalizacion",
        "complementacion humana", "lcl"
    ]):
        return elegir(INFORMACION_IMPACTOS)

    if coincide_alguna(t, [
        "piloto", "pilotos", "sincronizacion"
    ]):
        return elegir(INFORMACION_PILOTOS)

    if coincide_alguna(t, [
        "angel", "angeles", "apostol", "apostoles"
    ]):
        return elegir(INFORMACION_ANGELES)

    if coincide_alguna(t, [
        "nerv", "organizacion", "organizacion nerv",
        "comandante", "geofront"
    ]):
        return elegir(INFORMACION_NERV)

    if coincide_alguna(t, [
        "evangelion", "anime", "serie"
    ]):
        return elegir(INFORMACION_EVA + INFORMACION_IMPACTOS + INFORMACION_ANGELES)

    if coincide_alguna(t, [
        "eva", "unidad", "robot gigante",
        "campo at"
    ]):
        return elegir(INFORMACION_EVA)

    if coincide_alguna(t, [
        "jajaja", "xd", "lol", "que risa"
    ]):
        return elegir(BROMAS)

    if coincide_alguna(t, [
        "aburrido", "aburrida",
        "no hay nada que hacer"
    ]):
        return elegir(PREGUNTAS_MISATO)

    if coincide_alguna(t, [
        "cansado", "cansada",
        "estoy triste", "dia dificil",
        "mal dia"
    ]):
        return elegir([
            "Vaya... ¿quieres contarme qué pasó?",
            "A veces los días se complican. Tómate un respiro.",
            "Te escucho. No tienes que explicarlo todo de golpe.",
            "Bueno, podemos hablar un rato si te apetece."
        ])

    if coincide_alguna(t, [
        "broma", "cuenta algo gracioso",
        "hazme reir"
    ]):
        return elegir(BROMAS)

    if coincide_alguna(t, [
        "gustos", "que te gusta",
        "que prefieres", "comida favorita",
        "musica favorita"
    ]):
        return elegir(GUSTOS)

    return None


# =========================================================
# RESPUESTAS A PREGUNTAS SOBRE MISATO
# =========================================================

RESPUESTAS_MISATO = {
    "gusto": [
        "Me gusta salir, conversar y disfrutar de mi tiempo libre.",
        "El café, las buenas conversaciones y tener un día sin problemas de NERV.",
        "Me gustan las personas con las que puedo hablar tranquilamente."
    ],

    "nombre": [
        "Misato Katsuragi. Comandante de operaciones de NERV. ¿Necesitas algo más?",
        "Soy Misato Katsuragi. Aunque puedes llamarme simplemente Misato.",
        "Misato. No hace falta tanta formalidad."
    ],

    "edad": [
        "Tengo 29 años. ¿Por qué? ¿Parecía más joven?",
        "Veintinueve. Y sí, tengo bastante experiencia acumulada.",
        "29 años. No hace falta que lo repitas por todo el servidor."
    ],

    "trabajo": [
        "Soy comandante de operaciones de NERV. Tengo suficientes informes como para llenar una habitación.",
        "Trabajo en NERV, coordinando las operaciones de los Evangelion.",
        "Comandante de operaciones. Aunque a veces parece que también soy niñera."
    ],

    "estado": [
        "Estoy bien. Un poco ocupada, pero nada nuevo.",
        "Más o menos. Necesitaría unas vacaciones.",
        "Todo tranquilo por ahora. Crucemos los dedos."
    ],

    "comida": [
        "Me gusta disfrutar de una buena comida después de un día complicado.",
        "No soy demasiado exigente cuando tengo hambre.",
        "Algo rico y sin tener que cocinarlo yo. Eso sería perfecto."
    ]
}


def responder_misato(texto):
    t = normalizar(texto)

    if coincide_alguna(t, ["como te llamas", "quien eres", "tu nombre"]):
        return elegir(RESPUESTAS_MISATO["nombre"])

    if coincide_alguna(t, ["cuantos anos", "que edad tienes", "tu edad"]):
        return elegir(RESPUESTAS_MISATO["edad"])

    if coincide_alguna(t, ["donde trabajas", "que trabajo tienes", "tu trabajo"]):
        return elegir(RESPUESTAS_MISATO["trabajo"])

    if coincide_alguna(t, ["como estas", "estas bien", "que tal estas"]):
        return elegir(RESPUESTAS_MISATO["estado"])

    if coincide_alguna(t, ["comida favorita", "que comes", "comida te gusta"]):
        return elegir(RESPUESTAS_MISATO["comida"])

    if coincide_alguna(t, [
        "que te gusta", "que prefieres",
        "tus gustos", "que haces en tu tiempo libre"
    ]):
        return elegir(RESPUESTAS_MISATO["gusto"])

    return None


# =========================================================
# RECONOCIMIENTO DE PREGUNTAS Y CONTEXTO
# =========================================================

def detectar_contexto(texto):
    t = normalizar(texto)

    temas = [
        ("shinji", ["shinji"]),
        ("asuka", ["asuka"]),
        ("rei", ["rei", "ayanami"]),
        ("kaworu", ["kaworu"]),
        ("impactos", ["impacto", "impactos", "instrumentalizacion", "lcl"]),
        ("pilotos", ["piloto", "pilotos", "sincronizacion"]),
        ("angeles", ["angel", "angeles", "apostol", "apostoles"]),
        ("nerv", ["nerv", "geofront"]),
        ("eva", ["evangelion", "eva", "unidad", "campo at"]),
        ("trabajo", ["trabajo", "comandante"]),
        ("gustos", ["gusta", "prefieres", "favorito"]),
        ("comida", ["comida", "comer"]),
        ("musica", ["musica", "cancion"])
    ]

    for tema, palabras in temas:
        if coincide_alguna(t, palabras):
            return tema

    return None


def responder_pregunta(texto, canal_id):
    t = normalizar(texto)

    respuesta = responder_misato(texto)

    if respuesta:
        return respuesta

    if coincide_alguna(t, [
        "hola",
        "buenas",
        "buenos dias",
        "buenas tardes",
        "buenas noches",
        "que tal",
        "como estas",
        "como va todo"
    ]):
        return elegir(SALUDOS)

    tema = detectar_contexto(texto)

    if tema:
        contexto_canal[canal_id] = tema

    else:
        tema_anterior = contexto_canal.get(canal_id)

        if tema_anterior and coincide_alguna(t, [
            "y ella", "y el", "y esa",
            "y ese", "y tu", "y que",
            "y el otro"
        ]):
            tema = tema_anterior

    if tema == "shinji":
        return elegir(PERSONAJES["shinji"])

    if tema == "asuka":
        return elegir(PERSONAJES["asuka"])

    if tema == "rei":
        return elegir(PERSONAJES["rei"])

    if tema == "kaworu":
        return elegir(PERSONAJES["kaworu"])

    if tema == "impactos":
        return elegir(INFORMACION_IMPACTOS)

    if tema == "pilotos":
        return elegir(INFORMACION_PILOTOS)

    if tema == "angeles":
        return elegir(INFORMACION_ANGELES)

    if tema == "nerv":
        return elegir(INFORMACION_NERV)

    if tema == "eva":
        return elegir(INFORMACION_EVA)

    if es_pregunta(texto):
        return elegir([
            "¿Mmm? Buena pregunta. ¿Puedes darme un poco más de contexto?",
            "Depende de lo que quieras saber. Explícame un poco más.",
            "No estoy completamente segura. ¿A qué te refieres exactamente?",
            "Esa pregunta necesita un poco más de información."
        ])

    return None


# =========================================================
# RESPUESTAS SEGUN EL HUMOR
# =========================================================

def adaptar_respuesta(respuesta):
    if humor_actual == "alegre":
        extras = [
            " ¡Je, je!",
            " ¡Eso me gusta!",
            " ¡Nada mal!",
            " Me alegra que hablemos de esto."
        ]

    elif humor_actual == "cansada":
        extras = [
            " Uf...",
            " Necesito café.",
            " Bueno, supongo que está bien.",
            " Y yo que quería descansar..."
        ]

    elif humor_actual == "irritada":
        extras = [
            " No me hagas empezar...",
            " En fin.",
            " No tengo paciencia para esto hoy.",
            " Bueno, ya veremos."
        ]

    else:
        extras = [
            "",
            "",
            " Bueno.",
            " Je."
        ]

    if random.random() < 0.35:
        respuesta += elegir(extras)

    return respuesta


# =========================================================
# COMANDOS GENERALES
# =========================================================

@bot.event
async def on_ready():
    cargar_estado()

    logger.info("Misato conectada como %s", bot.user)

    if not charla_espontanea.is_running():
        charla_espontanea.start()


@bot.command(name="ayuda", aliases=["help"])
async def ayuda(ctx):
    embed = discord.Embed(
        title="Misato Katsuragi | NERV",
        description="Manual de comandos. ¿Necesitas algo?",
        color=discord.Color.dark_red()
    )

    embed.add_field(
        name="Conversación",
        value=(
            "`!misato` — Habla conmigo\n"
            "`!hola` — Saludo\n"
            "`!broma` — Una de mis bromas\n"
            "`!gustos` — Mis preferencias\n"
            "`!pregunta` — Una pregunta para ti\n"
            "`@Misato` — Pregunta o habla conmigo\n"
            "`Responder al bot` — Continúa una conversación"
        ),
        inline=False
    )

    embed.add_field(
        name="Palabras que reconoce",
        value=(
            "Shinji, Asuka, Rei, Kaworu\n"
            "Evangelion, EVA, pilotos, Ángeles, Impacto\n"
            "NERV, Gendo, Ritsuko, Kaji, café"
        ),
        inline=False
    )

    embed.add_field(
        name="Evangelion",
        value=(
            "`!nerv` — Información de NERV\n"
            "`!evangelion` — Hablar de Evangelion\n"
            "`!eva` — Información sobre los EVA\n"
            "`!personajes` — Personajes de la serie\n"
            "`!shinji` — Mi opinión sobre Shinji\n"
            "`!asuka` — Mi opinión sobre Asuka\n"
            "`!rei` — Mi opinión sobre Rei"
        ),
        inline=False
    )

    embed.add_field(
        name="Servidor",
        value=(
            "`!limpiar 10` — Limpia mensajes\n"
            "`!kick @usuario` — Expulsa a un miembro\n"
            "`!ban @usuario` — Banea a un miembro"
        ),
        inline=False
    )

    embed.set_footer(text="NERV | Misato Katsuragi")
    await ctx.send(embed=embed)


@bot.command(name="hola")
async def hola(ctx):
    await ctx.send(adaptar_respuesta(elegir(SALUDOS)))


@bot.command(name="misato")
async def misato(ctx):
    await ctx.send(adaptar_respuesta(
        elegir(BROMAS + COMENTARIOS + GUSTOS)
    ))


@bot.command(name="broma")
async def broma(ctx):
    await ctx.send(adaptar_respuesta(elegir(BROMAS)))


@bot.command(name="gustos")
async def gustos(ctx):
    await ctx.send(adaptar_respuesta(elegir(GUSTOS)))


@bot.command(name="pregunta")
async def pregunta(ctx):
    await ctx.send(adaptar_respuesta(elegir(PREGUNTAS_MISATO)))


@bot.command(name="nerv")
async def nerv(ctx):
    await ctx.send(elegir(INFORMACION_NERV))


@bot.command(name="evangelion")
async def evangelion(ctx):
    await ctx.send(
        "¿Evangelion? Vaya, parece que tenemos bastante de qué hablar. "
        + elegir(INFORMACION_NERV + INFORMACION_EVA)
    )


@bot.command(name="eva")
async def eva(ctx):
    await ctx.send(elegir(INFORMACION_EVA))


@bot.command(name="personajes")
async def personajes(ctx):
    await ctx.send(
        "Tenemos a Shinji, Asuka, Rei, Kaworu, Gendo, Ritsuko y muchos más. "
        "¿Sobre quién quieres hablar?"
    )


@bot.command(name="shinji")
async def shinji(ctx):
    await ctx.send(elegir(PERSONAJES["shinji"]))


@bot.command(name="asuka")
async def asuka(ctx):
    await ctx.send(elegir(PERSONAJES["asuka"]))


@bot.command(name="rei")
async def rei(ctx):
    await ctx.send(elegir(PERSONAJES["rei"]))


# =========================================================
# MODERACION
# =========================================================

def es_moderador(ctx):
    return (
        ctx.author.id == OWNER_ID
        or ctx.author.guild_permissions.manage_messages
        or ctx.author.guild_permissions.administrator
    )


@bot.command(name="limpiar")
@commands.bot_has_permissions(
    manage_messages=True,
    read_message_history=True
)
async def limpiar(ctx, cantidad: int = 5):
    if not es_moderador(ctx):
        await ctx.send("No tienes permisos para hacer eso.")
        return

    if cantidad < 1 or cantidad > 100:
        await ctx.send("Indica una cantidad entre 1 y 100.")
        return

    borrados = await ctx.channel.purge(limit=cantidad + 1)

    aviso = await ctx.send(
        f"Limpieza completada. Mensajes eliminados: {len(borrados) - 1}."
    )

    await asyncio.sleep(4)

    try:
        await aviso.delete()
    except discord.HTTPException:
        pass


@bot.command(name="kick")
@commands.bot_has_permissions(kick_members=True)
async def kick(ctx, miembro: discord.Member, *, motivo="Sin motivo indicado"):
    if not es_moderador(ctx):
        await ctx.send("No tienes autorización para esa operación.")
        return

    if miembro == ctx.author or miembro == bot.user:
        await ctx.send("No puedes utilizar ese comando con ese objetivo.")
        return

    if ctx.guild.owner_id != ctx.author.id and miembro.top_role >= ctx.author.top_role:
        await ctx.send("No puedes expulsar a alguien con un rango igual o superior al tuyo.")
        return

    if miembro.top_role >= ctx.guild.me.top_role:
        await ctx.send("Mi rango es demasiado bajo para expulsar a ese miembro.")
        return

    await miembro.kick(reason=f"{ctx.author}: {motivo}")

    await ctx.send(
        f"{miembro} ha sido expulsado. Motivo: {motivo}"
    )


@bot.command(name="ban")
@commands.bot_has_permissions(ban_members=True)
async def ban(ctx, miembro: discord.Member, *, motivo="Sin motivo indicado"):
    if not es_moderador(ctx):
        await ctx.send("No tienes autorización para esa operación.")
        return

    if miembro == ctx.author or miembro == bot.user:
        await ctx.send("No puedes utilizar ese comando con ese objetivo.")
        return

    if ctx.guild.owner_id != ctx.author.id and miembro.top_role >= ctx.author.top_role:
        await ctx.send("No puedes banear a alguien con un rango igual o superior al tuyo.")
        return

    if miembro.top_role >= ctx.guild.me.top_role:
        await ctx.send("Mi rango es demasiado bajo para banear a ese miembro.")
        return

    await miembro.ban(reason=f"{ctx.author}: {motivo}")

    await ctx.send(
        f"{miembro} ha sido baneado. Motivo: {motivo}"
    )


# =========================================================
# BIENVENIDAS
# =========================================================

@bot.event
async def on_member_join(member):
    if member.bot:
        return

    for canal in member.guild.text_channels:
        if canal.name.lower() in (
            "general", "bienvenida", "chat"
        ):
            await canal.send(
                f"¡Hey, {member.mention}! Bienvenido al servidor. "
                "Soy Misato Katsuragi. Ponte cómodo y no hagas demasiados desastres."
            )
            break


# =========================================================
# CONVERSACION ESPONTANEA
# =========================================================

def elegir_respuesta_espontanea():
    grupos = [
        (SALUDOS, 1),
        (BROMAS, 3),
        (COMENTARIOS, 3),
        (GUSTOS, 2),
        (PREGUNTAS_MISATO, 3),
        (INFORMACION_NERV, 1),
        (INFORMACION_EVA, 1)
    ]

    lista = []

    for respuestas, peso in grupos:
        lista.extend(respuestas * peso)

    return adaptar_respuesta(elegir(lista))


@tasks.loop(minutes=15)
async def charla_espontanea():
    ahora = time.time()

    candidatos = [
        canal_id
        for canal_id, ultima in ultimo_canal_activo.items()
        if ahora - ultima < 3600
        and ahora - ultimo_mensaje_espontaneo.get(canal_id, 0) > 2700
    ]

    if not candidatos:
        return

    if random.random() > 0.35:
        return

    canal_id = elegir(candidatos)
    canal = bot.get_channel(canal_id)

    if canal is None:
        return

    try:
        await canal.send(elegir_respuesta_espontanea())
        ultimo_mensaje_espontaneo[canal_id] = ahora

    except (discord.Forbidden, discord.HTTPException):
        logger.warning(
            "No pude enviar un mensaje espontáneo en %s",
            canal_id
        )


@charla_espontanea.before_loop
async def antes_de_charla():
    await bot.wait_until_ready()


# =========================================================
# INTERACCION CON SOAP
# =========================================================

FRASES_SOAP = [
    "¡Soap! ¿Otra vez metido en problemas?",
    "MacTavish, espero que esta vez tengas un plan decente.",
    "Soap, ¿puedes explicarme por qué siempre hay tanto ruido cuando apareces?",
    "¡Ah, eres tú! ¿Qué tal va la 141?",
    "Dile a Price que no pienso rellenar más informes hoy.",
    "Soap, tengo una pregunta: ¿alguna vez haces algo tranquilamente?",
    "Me pregunto cuánto tardarías en causar un problema en NERV.",
    "¡Hola, Soap! ¿Cómo está el equipo?",
    "Creo que voy a necesitar café antes de escuchar tu próximo informe."
]


# =========================================================
# RESPUESTAS A MENSAJES
# =========================================================

def es_mensaje_para_misato(texto):
    activadores = [
        "misato",
        "katsuragi",
        "comandante",
        "nerv"
    ]

    return coincide_alguna(texto, activadores)


def es_mencion_a_misato(message):
    if bot.user is None:
        return False

    user_id = bot.user.id
    mencion_literal = re.search(
        rf"<@!?{user_id}>",
        message.content
    )

    return (
        mencion_literal is not None
        or user_id in message.raw_mentions
        or any(mention.id == user_id for mention in message.mentions)
    )


async def es_respuesta_a_misato(message):
    referencia = message.reference

    if referencia is None or referencia.message_id is None:
        return False

    mensaje_referenciado = referencia.resolved

    if not isinstance(mensaje_referenciado, discord.Message):
        try:
            mensaje_referenciado = await message.channel.fetch_message(
                referencia.message_id
            )
        except discord.NotFound:
            return False
        except discord.Forbidden:
            return False
        except discord.HTTPException as error:
            logger.warning("No pude revisar el mensaje citado: %s", error)
            return False

    return (
        bot.user is not None
        and mensaje_referenciado.author.id == bot.user.id
    )


@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    if message.guild is None:
        await bot.process_commands(message)
        return

    # Registrar actividad humana
    if not message.author.bot:
        ultimo_canal_activo[message.channel.id] = time.time()
        registrar_actividad()

    # Procesar comandos
    await bot.process_commands(message)

    if message.content.startswith("!"):
        return

    # Ignorar otros bots salvo Soap
    if message.author.bot:

        if SOAP_BOT_ID and message.author.id == SOAP_BOT_ID:
            ahora = time.time()
            ultimo = cooldown_soap.get(message.channel.id, 0)

            if ahora - ultimo > 25 and random.random() < 0.40:
                await message.channel.send(
                    elegir(FRASES_SOAP)
                )

                cooldown_soap[message.channel.id] = ahora

        return

    respuesta_a_misato = await es_respuesta_a_misato(message)

    texto = message.content
    t = normalizar(texto)

    ahora = time.time()
    ultimo = cooldown_respuestas.get(message.channel.id, 0)

    mencionada = es_mencion_a_misato(message)
    llamada = es_mensaje_para_misato(t)
    dirigido = mencionada or llamada or respuesta_a_misato

    if message.raw_mentions:
        logger.info(
            "Menciones en canal %s: IDs=%s; ID de Misato=%s",
            message.channel.id,
            message.raw_mentions,
            bot.user.id if bot.user else None
        )

    if mencionada:
        logger.info("Mención de Misato recibida en canal %s", message.channel.id)

    if ahora - ultimo < 12 and not dirigido:
        return

    # Preguntas sobre Misato
    respuesta_misato = responder_misato(texto)

    if respuesta_misato and (
        dirigido
        or "tu " in t
        or "te gusta" in t
        or "quien eres" in t
        or "como te llamas" in t
    ):
        await message.channel.send(
            adaptar_respuesta(respuesta_misato)
        )

        cooldown_respuestas[message.channel.id] = ahora
        return

    # Preguntas directas
    if dirigido:
        respuesta = responder_pregunta(
            texto,
            message.channel.id
        )

        if respuesta is None:
            respuesta = detectar_tema(texto)

        if respuesta is None:
            respuesta = elegir(COMENTARIOS + BROMAS)

        await message.channel.send(
            adaptar_respuesta(respuesta)
        )

        cooldown_respuestas[message.channel.id] = ahora
        return

    # Preguntas generales dirigidas a Misato
    if es_pregunta(texto):
        if coincide_alguna(t, [
            "tu ", "te gusta", "prefieres",
            "que opinas", "conoces",
            "sabes", "eres", "estas"
        ]):
            if random.random() < 0.55:
                respuesta = responder_pregunta(
                    texto,
                    message.channel.id
                )

                if respuesta:
                    await message.channel.send(
                        adaptar_respuesta(respuesta)
                    )

                    cooldown_respuestas[message.channel.id] = ahora
                    return

    # Conversación espontánea ocasional
    if len(t) > 5 and random.random() < 0.025:
        respuesta = detectar_tema(texto)

        if respuesta is None:
            respuesta = elegir(COMENTARIOS + BROMAS)

        await message.channel.send(
            adaptar_respuesta(respuesta)
        )

        cooldown_respuestas[message.channel.id] = ahora


# =========================================================
# ERRORES DE COMANDOS
# =========================================================

@bot.event
async def on_command_error(ctx, error):

    if isinstance(error, commands.CommandNotFound):
        return

    if isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(
            "Falta información. Usa `!ayuda` para revisar el comando."
        )
        return

    if isinstance(error, commands.BadArgument):
        await ctx.send(
            "No he podido reconocer ese usuario o argumento."
        )
        return

    if isinstance(error, commands.MissingPermissions):
        await ctx.send(
            "No tienes permisos para esa operación."
        )
        return

    if isinstance(error, commands.BotMissingPermissions):
        await ctx.send(
            "Me faltan permisos para cumplir esa orden."
        )
        return

    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(
            "Espera un poco. Estoy ocupada."
        )
        return

    logger.error("Error en comando: %s", error)

    await ctx.send(
        "Algo salió mal. Inténtalo de nuevo más tarde."
    )


# =========================================================
# ARRANQUE
# =========================================================

if not TOKEN:
    raise RuntimeError(
        "Falta la variable DISCORD_TOKEN en Render."
    )

cargar_estado()

threading.Thread(
    target=iniciar_servidor_web,
    daemon=True
).start()

bot.run(TOKEN)
