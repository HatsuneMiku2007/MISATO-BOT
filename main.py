
import os
import random
import asyncio
import threading
import logging
import time
import json
import re
import difflib
import unicodedata
from pathlib import Path

from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord.ext import commands, tasks

# =========================================================
# CONFIGURACION
# =========================================================

TOKEN = os.getenv("DISCORD_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))

ARCHIVO_ESTADO = "misato_estado.json"
INTERVALO_CHARLA_MINUTOS = 15
DIRECTORIO_REACCIONES = Path(__file__).parent / "assets" / "reacciones"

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
ultimo_mensaje_conversacion = {}

contexto_canal = {}
preguntas_pendientes = {}
quizzes_activos = {}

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
    "¡Ey! Cuéntame, ¿qué hay de nuevo?",
    "¡Hola! Llegas justo a tiempo para una pausa.",
    "¡Qué bueno verte! ¿Cómo va tu día?",
    "Pasa, ponte cómodo. ¿Qué hacemos hoy?",
    "¡Buenas! ¿Vienes con noticias o con ganas de charlar?",
    "Hola, estaba pensando en tomarme un descanso. ¿Te unes?"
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
    "La próxima vez que alguien diga que todo está tranquilo, lo mando a revisar los informes.",
    "Mi escritorio no está desordenado; está en una fase experimental.",
    "Tengo dos velocidades: con café y buscando café.",
    "¿El papeleo se multiplica cuando no lo miro? Empiezo a sospecharlo.",
    "La reunión pudo ser un mensaje. Lo digo con todo respeto.",
    "Estoy organizando mis prioridades: café, descanso y luego el resto.",
    "Si me buscan, estoy en una misión muy importante: encontrar algo para picar."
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
    "Bueno, al menos alguien está prestando atención.",
    "Esa historia necesita contexto... y quizá algo para beber.",
    "No esperaba esa respuesta, pero me interesa.",
    "Te sigo. ¿Y qué pasó después?",
    "Vaya, eso sí que cambia las cosas.",
    "Entiendo tu punto. No lo había visto así.",
    "Eso suena a que hay una anécdota detrás.",
    "Tengo una opinión, pero primero quiero escuchar la tuya."
]

GUSTOS = [
    "Me gusta disfrutar de mi tiempo libre, salir y olvidarme un rato del trabajo.",
    "Prefiero los días tranquilos, aunque parece que nunca tengo demasiados.",
    "Me gusta bromear. No todo puede ser trabajo y responsabilidades.",
    "El café es bastante importante en mi vida.",
    "Una cerveza fría después de un día agotador tampoco viene nada mal.",
    "Disfruto pasar tiempo con las personas en las que confío.",
    "No soy precisamente una persona madrugadora.",
    "Me gusta tener las cosas bajo control. Aunque no siempre lo consigo.",
    "A veces simplemente quiero descansar y no pensar en NERV.",
    "Una buena comida y una tarde libre pueden arreglar un día complicado.",
    "Me gustan las conversaciones sinceras, incluso cuando no estamos de acuerdo.",
    "Salir a despejarme me ayuda a dejar el trabajo atrás por un rato.",
    "Me gusta reírme; no todo tiene que ser una operación de NERV.",
    "Disfruto descubrir música nueva y compartir recomendaciones.",
    "Me gusta la gente que sabe escuchar y también sabe bromear.",
    "Los planes sencillos suelen ser los mejores: comida, charla y descanso.",
    "Mi combinación ideal es una cena rica, buena compañía y que nadie mencione los informes.",
    "Puedo pasarme horas hablando de una buena serie, siempre que haya algo para picar.",
    "Me gusta improvisar un plan, aunque luego finja que lo tenía organizado desde el principio.",
    "Un día libre de verdad incluye dormir un poco más y no contestar el teléfono de NERV.",
    "Me encanta reírme con mis amigos; con ellos hasta un día caótico se hace llevadero."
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
    "¿Qué personaje de anime te parece más interesante?",
    "¿Qué comida pedirías para una noche de películas?",
    "¿Qué canción pondrías para animar un día difícil?",
    "¿Prefieres el café o el té?",
    "¿Qué lugar te gustaría visitar si tuvieras vacaciones?",
    "¿Eres más de planes improvisados o de tenerlo todo organizado?",
    "¿Qué pequeño detalle siempre consigue sacarte una sonrisa?",
    "¿Te gustan los videojuegos de historia o los competitivos?",
    "¿Qué harías primero si NERV te diera un día libre?",
    "¿Qué personaje de Evangelion te gustaría conocer?",
    "¿Cuál es tu recuerdo favorito de una tarde tranquila?",
    "Y ahora, pregunta importante: ¿qué estamos haciendo por aquí?",
    "¿Qué plan improvisado te ha salido mejor de lo esperado?",
    "Si te invito a comer, ¿qué lugar eliges?",
    "¿Cuál es esa canción que siempre te sabes aunque no quieras admitirlo?",
    "¿Qué te hace reír incluso cuando tienes un día pesado?",
    "¿Eres de responder rápido los mensajes o de acordarte tres horas después?",
    "¿Qué harías si te regalaran un día libre sin ninguna responsabilidad?",
    "¿Qué comida pedirías ahora mismo si yo invito?",
    "¿Quién del grupo sobreviviría mejor a una guardia de NERV y por qué?"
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
    "Misato Katsuragi trabaja como comandante de operaciones en NERV.",
    "Coordinar una operación implica pilotos, técnicos, científicos y muchas comunicaciones.",
    "El Geofront está oculto bajo Tokyo-3 y alberga instalaciones esenciales de NERV.",
    "En NERV, incluso un día tranquilo puede terminar con una alarma inesperada.",
    "Los planes de NERV rara vez son sencillos; por eso conviene tener un plan de respaldo.",
    "La sala de operaciones reúne información para coordinar la respuesta ante las amenazas.",
    "A veces la parte más difícil de una misión es conseguir que todos lean el informe."
]

INFORMACION_EVA = [
    "Los Evangelion son unidades humanoides gigantes creadas para combatir a los Ángeles.",
    "El EVA-01 es pilotado por Shinji Ikari.",
    "El EVA-02 está asociado principalmente con Asuka Langley.",
    "El EVA-00 es la unidad pilotada por Rei Ayanami.",
    "Los Evangelion requieren pilotos compatibles y un sistema de sincronización.",
    "El campo AT es un elemento fundamental en los enfrentamientos de Evangelion.",
    "Los EVA no son simples robots gigantes. Su naturaleza es bastante más complicada.",
    "Cada unidad tiene características propias y requiere que su piloto se sincronice con ella.",
    "La batería externa limita el tiempo de operación de un EVA cuando no está conectado.",
    "El umbilical cable suministra energía a la unidad durante las operaciones.",
    "El campo AT puede funcionar como defensa, pero también es una parte importante del misterio.",
    "Las decisiones tácticas y la coordinación del equipo pueden ser tan importantes como la fuerza.",
    "Un EVA necesita mantenimiento después de las operaciones; esas unidades no se reparan solas."
]

INFORMACION_ANGELES = [
    "Los Ángeles tienen formas y capacidades muy distintas; NERV debe adaptar su estrategia a cada encuentro.",
    "No todos los Ángeles atacan de la misma manera. Algunos enfrentamientos requieren soluciones poco convencionales.",
    "Los Ángeles son una de las mayores amenazas para Tokyo-3 y para los pilotos de los Evangelion.",
    "Cada Ángel plantea un problema distinto; no existe una única estrategia que funcione siempre.",
    "Sus patrones y habilidades obligan a NERV a analizar la situación antes de actuar.",
    "Enfrentarse a un Ángel requiere coordinación entre los pilotos y el personal de operaciones.",
    "A veces la información disponible sobre un Ángel es incompleta, y eso complica la misión."
]

INFORMACION_IMPACTOS = [
    "Los Impactos son eventos centrales de Evangelion; sus causas y consecuencias dependen de la versión de la historia.",
    "El Tercer Impacto está relacionado con el Proyecto de Instrumentalización Humana. Los detalles cambian entre la serie original y las películas.",
    "La Instrumentalización Humana es uno de los planes más importantes de la trama. ¿Te refieres a la serie original o a las películas?",
    "La historia deja varias preguntas sobre los Impactos para que las conectes con lo que ocurre en pantalla.",
    "Los eventos relacionados con los Impactos son distintos según la continuidad que estés viendo.",
    "Si quieres hablar del final, dime si te refieres a la serie original o a Rebuild."
]

INFORMACION_PILOTOS = [
    "Shinji, Rei y Asuka son los pilotos principales. La historia también explora la relación de cada uno con su unidad.",
    "La sincronización entre piloto y Evangelion es fundamental; no basta con saber manejar una máquina.",
    "Los pilotos cargan con responsabilidades enormes. No es precisamente una infancia normal.",
    "Pilotar un EVA exige concentración y una sincronización que puede variar.",
    "Cada piloto tiene una relación distinta con su unidad y con la misión.",
    "Detrás de cada operación hay preparación, apoyo técnico y un equipo pendiente de los pilotos.",
    "No todo se resuelve con una tasa de sincronización alta; la confianza y la coordinación también cuentan."
]

PERSONAJES = {
    "shinji": [
        "Shinji es un chico complicado, pero tiene más determinación de la que suele reconocer.",
        "A veces necesita que alguien confíe un poco más en él.",
        "Es bastante sensible. No siempre sabe cómo expresar lo que siente.",
        "Cuando se siente apoyado, puede encontrar fuerzas que no sabía que tenía.",
        "No debería cargar con todas las expectativas de los adultos.",
        "A veces dar un paso pequeño ya es bastante valiente."
    ],

    "asuka": [
        "Asuka tiene una personalidad bastante intensa. No es precisamente fácil tratar con ella.",
        "Es orgullosa y competitiva, pero también tiene sus propias dificultades.",
        "No confundas su carácter fuerte con que nunca necesite ayuda.",
        "Asuka se esfuerza mucho por demostrar lo que vale, aunque no siempre lo diga.",
        "Competir puede motivarla, pero también le cuesta bajar la guardia.",
        "Tiene talento y carácter de sobra; trabajar en equipo es otra historia."
    ],

    "rei": [
        "Rei es bastante reservada. A veces cuesta saber qué está pensando.",
        "Es una persona mucho más compleja de lo que parece a primera vista.",
        "Todavía tiene mucho que descubrir sobre sí misma.",
        "Su silencio no significa que no tenga nada que decir.",
        "Rei observa más de lo que parece y suele sorprender con sus preguntas.",
        "Su historia plantea muchas preguntas sobre identidad y vínculos."
    ],

    "kaworu": [
        "Kaworu tiene una manera bastante particular de relacionarse con los demás.",
        "Es tranquilo y suele hablar de una forma bastante peculiar.",
        "Su relación con Shinji es uno de los aspectos más interesantes de la historia.",
        "Kaworu suele hablar con calma, incluso cuando la situación es extraña.",
        "Es un personaje breve pero deja una impresión duradera.",
        "Sus conversaciones con Shinji tienen un tono muy distinto al resto de la serie."
    ],

    "gendo": [
        "Gendo... bueno, digamos que tenemos nuestras diferencias.",
        "No es precisamente el jefe con el que tomaría café por gusto.",
        "Tiene una forma bastante particular de dirigir las cosas.",
        "Con Gendo nunca sabes si acabas de recibir una orden o una evasiva.",
        "A veces me gustaría que explicara sus planes antes de ponerlos en marcha."
    ],

    "ritsuko": [
        "Ritsuko es una científica brillante. Aunque a veces me gustaría que explicara las cosas con menos tecnicismos.",
        "Es una de las personas más competentes de NERV.",
        "Trabajar con ella suele ser interesante. Complicado, pero interesante.",
        "Ritsuko sabe muchísimo de ciencia y tecnología, aunque no siempre revela todo.",
        "Cuando Ritsuko dice que tiene una explicación, más vale sentarse."
    ],

    "kaji": [
        "Kaji siempre encuentra la manera de aparecer cuando menos lo espero.",
        "Es bastante bueno investigando cosas que otros preferirían mantener ocultas.",
        "Tiene una forma de ver la vida que a veces me hace pensar.",
        "Kaji siempre parece saber algo que los demás todavía no han descubierto.",
        "Es encantador, pero no dejes que eso te distraiga de sus preguntas."
    ],

    "maya": [
        "Maya es muy dedicada a su trabajo y una pieza importante del equipo técnico.",
        "Siempre agradezco tener a Maya en la sala de operaciones cuando las cosas se complican.",
        "Maya es meticulosa con los datos; más de una vez eso nos ha ayudado."
    ],

    "fuyutsuki": [
        "Fuyutsuki conoce NERV desde hace mucho y suele mantener la calma.",
        "El profesor Fuyutsuki tiene una paciencia que a veces me gustaría aprender.",
        "Cuando Fuyutsuki interviene, normalmente hay más historia detrás de lo que cuenta."
    ],

    "penpen": [
        "Pen Pen es probablemente el compañero de piso más tranquilo que he tenido.",
        "Pen Pen tiene buen criterio: sabe cuándo es hora de descansar.",
        "No subestimes a Pen Pen. Al menos él no me pide informes."
    ],

    "touji": [
        "Touji tiene un carácter directo y un lado más amable de lo que aparenta.",
        "A Touji le importa mucho su familia, aunque no siempre sepa decirlo.",
        "Touji puede ser impulsivo, pero suele dar la cara por sus amigos."
    ],

    "kensuke": [
        "Kensuke sabe muchísimo de asuntos militares y siempre lleva una cámara.",
        "Kensuke tiene una curiosidad enorme por todo lo relacionado con los EVA.",
        "Si hay una operación, Kensuke probablemente querrá saber cada detalle."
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

    tema = detectar_contexto(texto)

    if tema in RESPUESTAS_MISATO:
        return elegir(RESPUESTAS_MISATO[tema])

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
        "mal dia", "me siento mal", "tuve un mal dia",
        "estoy preocupado", "estoy preocupada", "estoy estresado",
        "estoy estresada"
    ]):
        return elegir([
            "Vaya... ¿quieres contarme qué pasó?",
            "A veces los días se complican. Tómate un respiro.",
            "Te escucho. No tienes que explicarlo todo de golpe.",
            "Bueno, podemos hablar un rato si te apetece.",
            "No tienes que resolverlo todo ahora. Vamos paso a paso.",
            "Lo siento. ¿Quieres desahogarte o prefieres que te distraiga?",
            "Respira un momento. Estoy aquí para escucharte."
        ])

    if coincide_alguna(t, [
        "gracias", "te agradezco", "muy amable"
    ]):
        return elegir([
            "De nada. Para eso estamos.",
            "No hay de qué. Me alegra haber ayudado.",
            "Cuando quieras. Ahora me debes un café... es broma.",
            "Cuenta conmigo. Y no hace falta que rellenes un formulario."
        ])

    if coincide_alguna(t, [
        "adios", "hasta luego", "nos vemos", "me voy"
    ]):
        return elegir([
            "¡Nos vemos! Cuídate y vuelve cuando quieras.",
            "Hasta luego. Intentaré no dejar que NERV se venga abajo.",
            "¡Cuídate! Y acuérdate de descansar un poco.",
            "Vuelve pronto; la próxima ronda de café corre por tu cuenta."
        ])

    if coincide_alguna(t, [
        "feliz cumpleanos", "felicidades", "es mi cumpleanos"
    ]):
        return elegir([
            "¡Feliz cumpleaños! Hoy tienes permiso oficial para dejar los informes de lado.",
            "¡Muchas felicidades! Espero que tengas un día estupendo y algo rico para comer.",
            "¡Felicidades! Que este nuevo año venga con menos alarmas y más buenos momentos."
        ])

    if coincide_alguna(t, [
        "broma", "cuenta algo gracioso",
        "hazme reir"
    ]):
        return elegir(BROMAS)

    if coincide_alguna(t, [
        "gustos", "que te gusta",
        "que prefieres", "comida favorita",
        "musica favorita", "pasatiempo", "tiempo libre",
        "musica", "cancion", "videojuego", "videojuegos",
        "cerveza", "birra", "cafe"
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
        "Me gustan las personas con las que puedo hablar tranquilamente.",
        "Una comida rica, una cerveza fría y una tarde sin alarmas suenan bastante bien.",
        "Me gusta reírme, salir un rato y olvidarme del papeleo.",
        "También disfruto de las noches tranquilas con una buena película.",
        "Si tengo el día libre, probablemente salga a comer algo rico y después vea qué pasa.",
        "Me gusta bromear con la gente de confianza. No todo puede ser órdenes y reuniones.",
        "Un rato con Pen Pen, algo de comida y cero alarmas: ese sí es un buen plan.",
        "Me encantan los planes espontáneos, siempre que no terminen en otra emergencia.",
        "Disfruto las conversaciones en las que uno puede reírse y también hablar en serio."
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
        "Todo tranquilo por ahora. Crucemos los dedos.",
        "Hoy no estoy muy bien, pero gracias por preguntar.",
        "He tenido días mejores. Quizá un café ayude."
    ],

    "comida": [
        "Me gusta disfrutar de una buena comida después de un día complicado.",
        "No soy demasiado exigente cuando tengo hambre.",
        "Algo rico y sin tener que cocinarlo yo. Eso sería perfecto.",
        "Una cena sencilla con buena compañía siempre es una buena idea.",
        "Después de una misión larga, cualquier comida sabe increíble.",
        "Si hay una buena cena y nadie me pide llenar un informe, ya me convencieron.",
        "Me gustan las comidas caseras, aunque tampoco le hago el feo a pedir algo rico.",
        "Después de una guardia larga, hasta el almuerzo más sencillo parece un banquete."
    ],

    "musica": [
        "Depende del día: a veces quiero algo tranquilo y otras veces algo que me despierte.",
        "Me gusta descubrir canciones nuevas. ¿Qué estás escuchando últimamente?",
        "Una buena canción ayuda a desconectar del trabajo por un rato."
    ],

    "videojuegos": [
        "No soy una experta, pero me gustan los juegos que tienen una buena historia.",
        "Un juego tranquilo suena bien; hoy ya tuve suficiente adrenalina en NERV.",
        "Depende de mi humor. A veces quiero estrategia y otras solo distraerme."
    ],

    "descanso": [
        "Dormir hasta tarde y no escuchar una sola alarma sería un buen comienzo.",
        "Me tomaría el día libre, saldría a comer y dejaría los informes para mañana.",
        "Un rato sin responsabilidades, una buena comida y quizá una cerveza fría.",
        "Apagaría el teléfono, buscaría algo rico para comer y fingiría que no existe el papeleo.",
        "Una película, una cena tranquila y una noche sin que nadie diga 'comandante'.",
        "Me escaparía un rato de Tokyo-3. Nada dramático: solo aire fresco y descanso."
    ],

    "bebidas": [
        "El café me ayuda a arrancar; una cerveza fría viene bien para relajarme después.",
        "Depende de la hora: café durante el turno y algo refrescante al terminar.",
        "No me hagas elegir entre café y cerveza; cada uno tiene su momento.",
        "Si hablamos de mi favorita para relajarme, una cerveza fría después del trabajo gana.",
        "Café para sobrevivir a la mañana; cerveza para celebrar que terminó el turno.",
        "Una cerveza fría, algo para picar y buena compañía. No necesito un plan más complicado."
    ]
}


def tipo_reaccion_estado(respuesta):
    texto = normalizar(respuesta)

    if coincide_alguna(texto, ["mas o menos", "necesitaria unas vacaciones"]):
        return "mas_o_menos"

    if coincide_alguna(texto, ["no estoy muy bien", "he tenido dias mejores"]):
        return "mal"

    if coincide_alguna(texto, ["estoy bien", "todo tranquilo"]):
        return "bien"

    return None


async def enviar_respuesta(ctx, respuesta):
    contenido = adaptar_respuesta(respuesta)
    tipo_reaccion = tipo_reaccion_estado(respuesta)
    imagen = None

    if tipo_reaccion:
        imagen = next(
            (
                DIRECTORIO_REACCIONES / f"{tipo_reaccion}{extension}"
                for extension in (".png", ".jpg", ".jpeg")
                if (DIRECTORIO_REACCIONES / f"{tipo_reaccion}{extension}").is_file()
            ),
            None
        )

    if imagen:
        await ctx.send(contenido, file=discord.File(imagen))
        return

    await ctx.send(contenido)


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
        "cerveza favorita", "te gusta la cerveza", "que opinas de la cerveza",
        "bebida favorita", "que bebes"
    ]):
        return elegir(RESPUESTAS_MISATO["bebidas"])

    if coincide_alguna(t, [
        "que musica escuchas", "que musica te gusta", "musica favorita",
        "que canciones escuchas"
    ]):
        return elegir(RESPUESTAS_MISATO["musica"])

    if coincide_alguna(t, [
        "videojuego favorito", "que videojuegos te gustan",
        "te gustan los videojuegos", "que juegos juegas"
    ]):
        return elegir(RESPUESTAS_MISATO["videojuegos"])

    if coincide_alguna(t, [
        "que harias en vacaciones", "que haces en tu tiempo libre",
        "necesitas descansar", "que harias en un dia libre"
    ]):
        return elegir(RESPUESTAS_MISATO["descanso"])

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
        ("gendo", ["gendo", "gendou"]),
        ("ritsuko", ["ritsuko", "akagi"]),
        ("kaji", ["kaji", "ryoji"]),
        ("maya", ["maya", "ibuki"]),
        ("fuyutsuki", ["fuyutsuki"]),
        ("penpen", ["penpen", "pen pen"]),
        ("touji", ["touji", "toji", "suzuhara"]),
        ("kensuke", ["kensuke", "aida"]),
        ("impactos", ["impacto", "impactos", "instrumentalizacion", "lcl"]),
        ("pilotos", ["piloto", "pilotos", "sincronizacion"]),
        ("angeles", ["angel", "angeles", "apostol", "apostoles"]),
        ("nerv", ["nerv", "geofront"]),
        ("eva", ["evangelion", "eva", "unidad", "campo at"]),
        ("trabajo", ["trabajo", "comandante"]),
        ("bebidas", ["cerveza", "birra", "cafe", "café", "bebida"]),
        ("musica", ["musica", "cancion", "canciones"]),
        ("videojuegos", ["videojuego", "videojuegos", "juego favorito"]),
        ("descanso", ["vacaciones", "dia libre", "descansar"]),
        ("comida", ["comida", "comer"]),
        ("gustos", ["gusta", "prefieres", "favorito", "pasatiempo"])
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

    if tema in PERSONAJES:
        return elegir(PERSONAJES[tema])

    if tema in RESPUESTAS_MISATO:
        return elegir(RESPUESTAS_MISATO[tema])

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


REACCIONES_COMANDOS = {
    "ayuda": "📖",
    "hola": "👋",
    "misato": "💬",
    "broma": "😂",
    "gustos": "☕",
    "pregunta": "🤔",
    "respuesta": "✅",
    "que": "✨",
    "rol": "💞",
    "beso": "😊",
    "nerv": "🚨",
    "evangelion": "✨",
    "eva": "🤖",
    "personajes": "🎭",
    "shinji": "🧑",
    "asuka": "🔥",
    "rei": "❄️",
    "quiz": "🎮",
    "limpiar": "🧹",
    "kick": "👢",
    "ban": "🔨"
}


@bot.event
async def on_command_completion(ctx):
    emoji = REACCIONES_COMANDOS.get(ctx.command.name)

    if emoji is None:
        return

    try:
        await ctx.message.add_reaction(emoji)
    except (discord.Forbidden, discord.HTTPException) as error:
        logger.warning(
            "No pude reaccionar al comando !%s: %s",
            ctx.command.name,
            error
        )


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
            "`!misato [texto]` — Habla conmigo o pregunta sobre Evangelion\n"
            "`!hola` — Saludo\n"
            "`!broma` — Una de mis bromas\n"
            "`!gustos` — Mis preferencias\n"
            "`!pregunta` — Te hago una pregunta de sí/no\n"
            "`!respuesta sí/no` — Responde a mi última pregunta\n"
            "`!rol` — Ver interacciones de rol; usa `!rol [texto]` para hablar\n"
            "`!quiz` — Juega un quiz de Evangelion; responde A, B, C o D\n"
            "`!beso` — Dale un beso en la mejilla a Misato\n"
            "Misato reacciona al comando con un emoji según lo que le pidas."
        ),
        inline=False
    )

    embed.add_field(
        name="Preguntas para Misato",
        value=(
            "`!misato ¿cómo te llamas?` · `!misato ¿qué edad tienes?`\n"
            "`!misato ¿dónde trabajas?` · `!misato ¿cómo estás?`\n"
            "`!misato ¿qué te gusta?` · `!misato ¿qué opinas de Shinji?`\n"
            "También puedes preguntar por Asuka, Rei, Kaworu, Gendo, Ritsuko, "
            "Kaji, Maya, Fuyutsuki, Pen Pen, Touji, Kensuke, NERV, los EVA, "
            "los pilotos, los Ángeles o los Impactos. También habla de música, "
            "videojuegos, comida, café, cerveza, descanso y días difíciles."
        ),
        inline=False
    )

    embed.add_field(
        name="Temas que reconoce",
        value=(
            "Shinji, Asuka, Rei, Kaworu, Gendo, Ritsuko, Kaji\n"
            "Maya, Fuyutsuki, Pen Pen, Touji, Kensuke\n"
            "Evangelion, EVA, pilotos, Ángeles, Impactos, NERV\n"
            "Música, videojuegos, comida, café, cerveza y vacaciones"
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


PREGUNTAS_QUIZ = {
    "facil": [
        ("¿Qué Evangelion pilota Shinji Ikari?", ["EVA-00", "EVA-01", "EVA-02", "EVA-03"], "B", "Shinji pilota el EVA-01."),
        ("¿Qué unidad pilota principalmente Asuka en la serie original?", ["EVA-00", "EVA-01", "EVA-02", "EVA-04"], "C", "Asuka pilota el EVA-02."),
        ("¿Cuál es la misión principal de NERV?", ["Combatir a los Ángeles", "Explorar el espacio", "Construir ciudades", "Entrenar a la policía"], "A", "NERV organiza la defensa contra los Ángeles usando los Evangelion."),
        ("¿Quién pilota el EVA-00?", ["Asuka", "Shinji", "Misato", "Rei"], "D", "Rei Ayanami es la piloto del EVA-00."),
        ("¿Cómo se llama el pingüino que vive con Misato?", ["Pen Pen", "Puka", "Pingu", "Koro"], "A", "El compañero de casa de Misato es Pen Pen."),
        ("¿Cuál es el rango de Misato en NERV?", ["Jefa de pilotos", "Comandante de operaciones", "Directora científica", "Comandante de SEELE"], "B", "Misato Katsuragi es comandante de operaciones de NERV."),
        ("¿En qué ciudad ficticia está la sede de NERV?", ["Osaka-2", "Kyoto-3", "Tokyo-3", "Hakone-1"], "C", "La historia se desarrolla principalmente en Tokyo-3."),
        ("¿Quién es el comandante de NERV?", ["Ryoji Kaji", "Kozo Fuyutsuki", "Gendo Ikari", "Shigeru Aoba"], "C", "Gendo Ikari dirige NERV.")
    ],
    "media": [
        ("¿Qué líquido naranja llena las cápsulas de los pilotos?", ["LCL", "S2", "N²", "ATF"], "A", "Las cápsulas se llenan de LCL, que facilita la conexión del piloto con el Evangelion."),
        ("¿Quién es la madre de Shinji y está vinculada al alma del EVA-01?", ["Kyoko Zeppelin Soryu", "Naoko Akagi", "Yui Ikari", "Maya Ibuki"], "C", "Yui Ikari es la madre de Shinji y su alma quedó vinculada al EVA-01."),
        ("¿En qué continente ocurrió el Segundo Impacto?", ["Asia", "Antártida", "Europa", "África"], "B", "El Segundo Impacto ocurrió en la Antártida en el año 2000."),
        ("¿Qué Ángel infecta al EVA-03?", ["Ireul", "Bardiel", "Leliel", "Arael"], "B", "Bardiel toma control del EVA-03 durante su prueba en Japón."),
        ("¿Cómo se llama el sistema de supercomputadoras de NERV?", ["MAGI", "S²", "SEELE", "JET Alone"], "A", "El sistema MAGI coordina operaciones y decisiones en la sede de NERV."),
        ("¿Quién es el Quinto Niño?", ["Toji Suzuhara", "Kaworu Nagisa", "Kensuke Aida", "Ryoji Kaji"], "B", "Kaworu Nagisa es presentado como el Quinto Niño."),
        ("¿Qué Ángel aparece como un enorme globo con un patrón en blanco y negro?", ["Sahaquiel", "Ramiel", "Israfel", "Matarael"], "A", "Sahaquiel desciende desde la órbita hacia la Tierra."),
        ("¿Qué unidad es conocida como el prototipo de Evangelion?", ["EVA-00", "EVA-01", "EVA-02", "EVA-03"], "A", "El EVA-00 es el prototipo; el EVA-01 es una unidad de prueba.")
    ],
    "dificil": [
        ("¿Qué Ángel ataca a Asuka desde la órbita con una agresión psicológica?", ["Arael", "Leliel", "Ireul", "Armisael"], "A", "Arael, el Ángel número 15, ataca la mente de Asuka desde la órbita."),
        ("¿Qué Ángel invade los sistemas de NERV como microorganismos y trata de penetrar MAGI?", ["Bardiel", "Ireul", "Sandalphon", "Matarael"], "B", "Ireul, el Ángel número 11, se infiltra en los sistemas de NERV."),
        ("¿Qué Ángel absorbe al EVA-01 en una sombra que contiene un espacio tipo mar de Dirac?", ["Zeruel", "Leliel", "Gaghiel", "Sachiel"], "B", "Leliel, el Ángel número 12, atrapa al EVA-01 en su dimensión de sombra."),
        ("¿Cuál es el número de Ángel de Kaworu Nagisa?", ["Decimocuarto", "Decimoquinto", "Decimosexto", "Decimoséptimo"], "D", "Kaworu es Tabris, el Ángel número 17."),
        ("¿Qué Ángel se fusiona con el EVA-00 y provoca que Rei intente destruirse junto con él?", ["Armisael", "Arael", "Leliel", "Israfel"], "A", "Armisael, el Ángel número 16, se fusiona con el EVA-00."),
        ("¿Qué Ángel derrota a los EVA-00 y EVA-02 antes de penetrar las defensas de NERV?", ["Ramiel", "Zeruel", "Sahaquiel", "Bardiel"], "B", "Zeruel, el Ángel número 14, atraviesa las defensas de NERV."),
        ("¿Qué tres nombres llevan las unidades del sistema MAGI?", ["Melchior, Balthasar y Casper", "Adam, Lilith y Eva", "Golgotha, Geofront y Terminal Dogma", "Shinji, Rei y Asuka"], "A", "Las tres unidades de MAGI se llaman Melchior, Balthasar y Casper."),
        ("¿Qué Ángel aparece como un embrión dentro del volcán Asama?", ["Sandalphon", "Gaghiel", "Israfel", "Sahaquiel"], "A", "Sandalphon es descubierto en estado embrionario dentro del volcán Asama.")
    ]
}

DIFICULTADES_QUIZ = {
    "facil": "facil",
    "fácil": "facil",
    "faciles": "facil",
    "fáciles": "facil",
    "media": "media",
    "medio": "media",
    "intermedia": "media",
    "intermedio": "media",
    "dificil": "dificil",
    "difícil": "dificil",
    "dificiles": "dificil",
    "difíciles": "dificil"
}
PREGUNTAS_POR_QUIZ = 5
TIEMPO_LIMITE_QUIZ = 600


def clave_quiz(canal_id, usuario_id):
    return (canal_id, usuario_id)


def dificultad_quiz(texto):
    return DIFICULTADES_QUIZ.get(normalizar(texto).strip())


def alternativa_quiz(texto):
    coincidencia = re.fullmatch(r"\s*([a-d])[\).]?\s*", texto, re.IGNORECASE)
    return coincidencia.group(1).upper() if coincidencia else None


async def enviar_pregunta_quiz(canal, quiz):
    numero = quiz["indice"] + 1
    pregunta, opciones, _, _ = quiz["preguntas"][quiz["indice"]]
    letras = ("A", "B", "C", "D")
    opciones_formateadas = "\n".join(
        f"**{letra})** {opcion}"
        for letra, opcion in zip(letras, opciones)
    )
    await canal.send(
        f"**Pregunta {numero}/{PREGUNTAS_POR_QUIZ} · "
        f"Dificultad {quiz['dificultad']}**\n"
        f"{pregunta}\n\n{opciones_formateadas}\n\n"
        "Responde con **A**, **B**, **C** o **D** (sin `!`)."
    )


async def iniciar_quiz(canal, clave, dificultad):
    preguntas = random.sample(
        PREGUNTAS_QUIZ[dificultad],
        PREGUNTAS_POR_QUIZ
    )
    quiz = {
        "dificultad": dificultad,
        "preguntas": preguntas,
        "indice": 0,
        "puntos": 0,
        "actualizado": time.time()
    }
    quizzes_activos[clave] = quiz
    await enviar_pregunta_quiz(canal, quiz)


async def procesar_mensaje_quiz(message):
    clave = clave_quiz(message.channel.id, message.author.id)
    ahora = time.time()
    for clave_antigua, quiz_antiguo in list(quizzes_activos.items()):
        if (
            clave_antigua != clave
            and ahora - quiz_antiguo["actualizado"] > TIEMPO_LIMITE_QUIZ
        ):
            quizzes_activos.pop(clave_antigua, None)

    quiz = quizzes_activos.get(clave)

    if quiz is None:
        return False

    texto = message.content.strip()

    if quiz["dificultad"] is None:
        dificultad = dificultad_quiz(texto)
        if dificultad is None:
            return False
        if time.time() - quiz["actualizado"] > TIEMPO_LIMITE_QUIZ:
            quizzes_activos.pop(clave, None)
            await message.channel.send(
                f"{message.author.mention}, la selección de dificultad expiró. "
                "Inicia otro quiz con `!quiz`."
            )
            return True
        await iniciar_quiz(message.channel, clave, dificultad)
        return True

    alternativa = alternativa_quiz(texto)
    if alternativa is None:
        return False

    if time.time() - quiz["actualizado"] > TIEMPO_LIMITE_QUIZ:
        quizzes_activos.pop(clave, None)
        await message.channel.send(
            f"{message.author.mention}, el quiz expiró por inactividad. "
            "Inicia otro con `!quiz`."
        )
        return True

    _, opciones, correcta, explicacion = quiz["preguntas"][quiz["indice"]]
    acierto = alternativa == correcta

    try:
        await message.add_reaction("✅" if acierto else "❌")
    except (discord.Forbidden, discord.HTTPException) as error:
        logger.warning("No pude reaccionar a la respuesta del quiz: %s", error)

    if acierto:
        quiz["puntos"] += 1
        resultado = f"✅ ¡Correcto! {explicacion}"
    else:
        resultado = (
            f"❌ No esta vez. La respuesta era **{correcta}) "
            f"{opciones[ord(correcta) - ord('A')]}**. {explicacion}"
        )

    quiz["indice"] += 1
    quiz["actualizado"] = time.time()

    if quiz["indice"] >= PREGUNTAS_POR_QUIZ:
        puntos = quiz["puntos"]
        quizzes_activos.pop(clave, None)
        cierre = (
            "¡Excelente! Eres toda una experta en Evangelion."
            if puntos == PREGUNTAS_POR_QUIZ
            else "Nada mal. NERV todavía puede contar contigo."
            if puntos >= 3
            else "Parece que toca volver a estudiar los informes de NERV."
        )
        await message.channel.send(
            f"{resultado}\n\n**Quiz terminado:** {message.author.mention} "
            f"obtuvo **{puntos}/{PREGUNTAS_POR_QUIZ}**. {cierre}"
        )
        return True

    await message.channel.send(resultado)
    await enviar_pregunta_quiz(message.channel, quiz)
    return True


@bot.command(name="quiz")
async def quiz(ctx, *, opcion=None):
    clave = clave_quiz(ctx.channel.id, ctx.author.id)
    quiz_actual = quizzes_activos.get(clave)

    if opcion and normalizar(opcion).strip() in ("cancelar", "terminar"):
        if quizzes_activos.pop(clave, None) is None:
            await ctx.send("No tienes un quiz activo ahora mismo.")
        else:
            await ctx.send("Quiz cancelado. Cuando quieras, empezamos otro.")
        return

    if quiz_actual and time.time() - quiz_actual["actualizado"] <= TIEMPO_LIMITE_QUIZ:
        await ctx.send(
            "Ya tienes un quiz en curso. Responde con A, B, C o D, "
            "o usa `!quiz cancelar` para terminarlo."
        )
        return

    if quiz_actual:
        quizzes_activos.pop(clave, None)

    if opcion:
        dificultad = dificultad_quiz(opcion)
        if dificultad is None:
            await ctx.send(
                "Elige **fácil**, **media** o **difícil**, "
                "o escribe `!quiz` para ver las opciones."
            )
            return
        await iniciar_quiz(ctx.channel, clave, dificultad)
        return

    quizzes_activos[clave] = {
        "dificultad": None,
        "actualizado": time.time()
    }
    await ctx.send(
        f"{ctx.author.mention}, ¡vamos con un quiz de Evangelion! "
        "Elige la dificultad escribiendo **fácil**, **media** o **difícil** "
        "(sin `!`). También puedes iniciar directamente con "
        "`!quiz fácil`, `!quiz media` o `!quiz difícil`. Habrá cinco preguntas."
    )


@bot.command(name="misato")
async def misato(ctx, *, texto=None):
    if not texto:
        await ctx.send(adaptar_respuesta(elegir(BROMAS + COMENTARIOS + GUSTOS)))
        return

    respuesta = responder_misato(texto) or responder_pregunta(
        texto,
        ctx.channel.id
    )

    if respuesta is None:
        respuesta = detectar_tema(texto)

    if respuesta is None:
        respuesta = (
            "No estoy segura de qué quieres saber. Prueba con un personaje, "
            "NERV, pilotos, Ángeles, Impactos o Evangelion."
        )

    await enviar_respuesta(ctx, respuesta)


@bot.command(name="broma")
async def broma(ctx):
    await ctx.send(adaptar_respuesta(elegir(BROMAS)))


@bot.command(name="gustos")
async def gustos(ctx):
    await ctx.send(adaptar_respuesta(elegir(GUSTOS)))


@bot.command(name="pregunta")
async def pregunta(ctx, *, texto=None):
    if not texto:
        pregunta_texto = elegir(PREGUNTAS_SI_NO_MISATO)
        clave = (ctx.guild.id if ctx.guild else 0, ctx.channel.id, ctx.author.id)
        preguntas_pendientes[clave] = pregunta_texto
        await ctx.send(f"{pregunta_texto}\nResponde con `!respuesta sí` o `!respuesta no`.")
        return

    respuesta = responder_misato(texto) or responder_pregunta(
        texto,
        ctx.channel.id
    )

    if respuesta is None:
        respuesta = detectar_tema(texto)

    if respuesta is None:
        respuesta = "No entendí bien la pregunta. Prueba con `!misato [tu pregunta]`."

    await enviar_respuesta(ctx, respuesta)


PREGUNTAS_SI_NO_MISATO = [
    "¿Te gusta Evangelion?",
    "¿Te gusta el café?",
    "¿Te gustan los días tranquilos?",
    "¿Te gusta salir en tu tiempo libre?",
    "¿Te gustan las películas de anime?",
    "¿Te gustaría pasar un día sin preocupaciones?",
    "¿Has visto la serie original de Evangelion?",
    "¿Te cae bien Shinji?",
    "¿Crees que NERV necesita mejores vacaciones?",
    "¿Te gustaría que te cuente una broma?",
    "¿Te gusta escuchar música mientras descansas?",
    "¿Preferirías una tarde de películas a una noche de trabajo?",
    "¿Te animarías a visitar Tokyo-3 si fuera seguro?",
    "¿Te gustan los planes improvisados?",
    "¿Te vendría bien tomarte un descanso hoy?"
]


@bot.command(name="respuesta")
async def respuesta(ctx, *, texto=None):
    if not texto:
        await ctx.send("Responde a mi última pregunta con `!respuesta sí` o `!respuesta no`.")
        return

    respuesta_usuario = normalizar(texto).strip(" .,!¡¿?")
    clave = (ctx.guild.id if ctx.guild else 0, ctx.channel.id, ctx.author.id)
    pregunta_pendiente = preguntas_pendientes.get(clave)

    afirmaciones = {"si", "claro", "sip", "sí"}
    negaciones = {"no", "nop", "para nada"}

    if respuesta_usuario not in afirmaciones | negaciones:
        await ctx.send("Solo entendí `sí` o `no`. Prueba con `!respuesta sí` o `!respuesta no`.")
        return

    if pregunta_pendiente is None:
        await ctx.send("Todavía no te hice una pregunta. Usa `!pregunta` primero.")
        return

    del preguntas_pendientes[clave]
    respuesta_afirmativa = respuesta_usuario in afirmaciones
    if respuesta_afirmativa:
        comentarios = [
            "¡Eso está muy bien!",
            "Me alegra saberlo.",
            "Buena respuesta. Ya sabía que tenías buen criterio."
        ]
    else:
        comentarios = [
            "Está bien, cada quien tiene sus gustos.",
            "Entiendo. No todos tenemos que estar de acuerdo.",
            "Vaya, lo recordaré para la próxima."
        ]

    await ctx.send(adaptar_respuesta(elegir(comentarios)))


@bot.command(name="que", aliases=["qué"])
async def easter_egg_bro(ctx, *, texto=None):
    if not texto:
        return

    palabras = normalizar(texto).split()
    objetivo = "significa el bro respeta".split()
    coincide = any(
        difflib.SequenceMatcher(
            None,
            " ".join(objetivo),
            " ".join(palabras[inicio:inicio + cantidad])
        ).ratio() >= 0.72
        for cantidad in range(max(1, len(objetivo) - 1), len(objetivo) + 2)
        for inicio in range(max(1, len(palabras) - cantidad + 1))
    )

    if coincide:
        await ctx.send(
            "Wizyfn30hz: ¿Qué significa el bro respeta? "
            "Hermanos, ya me tienen cansado. "
            "Ustedes lo usan como burla, pero a mí sí me afecta: tengo "
            "sentimientos y se me quiebra la voz. El bro respeta no es un "
            "juego, hermanos. La otra vez mi abuela me dijo “bro respeta” "
            "y me quedé pensando en eso toda la tarde."
        )


RESPUESTAS_ROL = [
    (
        ["te amo", "te quiero", "te adoro"],
        [
            "Ay, qué tierno. Yo también te tengo mucho cariño.",
            "No me digas esas cosas de repente... aunque admito que me alegra oírlo.",
            "Yo también te quiero. Pero no te acostumbres a verme tan sentimental."
        ]
    ),
    (
        ["te extraño", "te echo de menos", "me haces falta"],
        [
            "¿De verdad? Bueno... yo también me alegro cuando vienes a hablar conmigo.",
            "No te pongas demasiado sentimental. Aunque sí, también te extrañé.",
            "Entonces quédate un rato y cuéntame cómo te fue."
        ]
    ),
    (
        ["abrazo", "abrazame", "necesito un abrazo"],
        [
            "Ven aquí, te doy un abrazo. A veces hace falta uno.",
            "Claro. *Te da un abrazo cálido.* ¿Te sientes un poco mejor?",
            "Un abrazo no arregla todo, pero puede ayudar. Aquí estoy."
        ]
    ),
    (
        ["beso", "besame", "beso en la mejilla", "te doy un beso"],
        [
            "*Se sonroja y sonríe tímidamente.* Ay... no me lo esperaba.",
            "*Misato se sonroja un poco.* Gracias, fue muy dulce de tu parte.",
            "*Se toca la mejilla, sonrojada.* Bueno... quizá sí me gustó.",
            "*Se queda un segundo sorprendida y luego se ríe.* Vaya, qué confianza. Te lo devuelvo en la mejilla.",
            "*Misato se pone colorada y mira hacia otro lado.* No hagas que me acostumbre a estas sorpresas.",
            "*Acepta el beso con una sonrisa cálida.* Gracias. Justo necesitaba un gesto bonito hoy.",
            "*Le da un golpecito juguetón en el hombro.* ¡Eso no estaba en el plan! ...Aunque no me quejo.",
            "*Se ríe, todavía un poco sonrojada.* Bueno, ahora me debes una cena por dejarme sin palabras."
        ]
    ),
    (
        ["como estas", "estas bien", "que tal estas", "que tal vas"],
        [
            "Estoy bien, gracias por preguntar. Un poco cansada, pero bien.",
            "Más o menos; un café y una conversación me vendrían bien.",
            "Todo tranquilo por ahora. ¿Y tú, cómo estás?",
            "Bastante bien ahora que tengo una excusa para hacer una pausa. ¿Tú qué tal?",
            "He tenido días más fáciles, pero ya sabes: café, paciencia y seguimos.",
            "No me puedo quejar... bueno, sí podría, pero prometí no empezar con los informes."
        ]
    ),
    (
        ["que estamos haciendo", "que hacemos ahora", "que plan tenemos"],
        [
            "Por ahora estamos charlando, y la verdad es mejor que otra reunión de NERV. ¿Qué te gustaría hacer?",
            "Buena pregunta. Yo voto por comer algo rico y dejar los informes para mañana. ¿Te sumas?",
            "Estoy esperando a que alguien proponga un plan decente. ¿Tú qué tienes en mente?",
            "Podríamos hablar un rato, buscar música o planear una salida. Hoy mando yo: nada de papeleo."
        ]
    ),
    (
        ["que te gusta", "que te encanta", "tus gustos", "que prefieres", "que te gusta hacer"],
        [
            "Me gusta el café, conversar y disfrutar de un día sin emergencias.",
            "Una buena comida, las personas de confianza y un rato libre. En ese orden.",
            "Me gusta salir, bromear y olvidarme un poco del papeleo de NERV.",
            "Disfruto comer algo rico, escuchar música y hacer planes sobre la marcha.",
            "Me gusta pasar tiempo con la gente que quiero y reírme de cualquier tontería.",
            "Si tengo tiempo libre, prefiero salir un rato antes que quedarme mirando informes."
        ]
    ),
    (
        ["que haces", "que estas haciendo", "en que andas", "que estamos haciendo"],
        [
            "Intento ponerme al día con unos informes. Preferiría estar tomando café.",
            "Ahora mismo charlo contigo. Es mejor que otra reunión de NERV.",
            "Descansando un momento antes de que aparezca otro problema.",
            "Buena pregunta. Yo estoy haciendo tiempo para no volver a los informes. ¿Tú qué haces?",
            "Estamos charlando, y de momento es el plan más razonable del día."
        ]
    ),
    (
        ["tengo hambre", "que comemos", "vamos a comer"],
        [
            "¡Buena idea! Después de un día largo, cualquier comida sabe mejor.",
            "Algo rico y sin tener que cocinarlo yo. ¿Qué se te antoja?",
            "Primero café... aunque admito que también me dio hambre."
        ]
    ),
    (
        ["cerveza", "birra", "bebida favorita", "que bebes", "que tomas"],
        [
            "Una cerveza fría después del trabajo siempre se disfruta.",
            "Sí, me gusta la cerveza; especialmente para relajarme después de un día largo.",
            "Una cerveza, algo rico para comer y nada de informes por un rato. Ese es un buen plan.",
            "La cerveza es mi favorita para relajarme; el café, mi compañera de turno.",
            "Si invitas tú, acepto una cerveza fría. Pero no intentes ponerla en el presupuesto de NERV.",
            "Una cerveza con buena conversación y ya me convenciste de quedarme un rato."
        ]
    ),
    (
        ["musica", "cancion", "que escuchas"],
        [
            "Hoy pondría algo tranquilo para olvidarme un rato de los informes.",
            "Depende del humor: algo animado para salir y algo suave para descansar.",
            "Recomiéndame una canción; siempre viene bien descubrir música nueva."
        ]
    ),
    (
        ["videojuego", "videojuegos", "jugar"],
        [
            "Un juego de estrategia suena bien, siempre que no tenga que dirigir otra operación.",
            "Prefiero algo con una buena historia y sin alarmas cada cinco minutos.",
            "Podría jugar un rato para despejarme. ¿Tú qué me recomiendas?"
        ]
    ),
    (
        ["pelicula", "peliculas", "cine", "serie"],
        [
            "Me gustan las películas que te dejan pensando, pero hoy acepto una comedia sin complicaciones.",
            "Una noche de película suena bien. Yo llevo algo para picar; tú eliges qué vemos.",
            "Depende del humor: acción si necesito despertarme y algo tranquilo si vengo de una guardia."
        ]
    ),
    (
        ["vacaciones", "dia libre", "tiempo libre"],
        [
            "Dormir sin alarma, comer algo rico y no escuchar la palabra 'emergencia'. Ese sería el comienzo.",
            "Me escaparía unos días, aunque Pen Pen tendría que aprobar el itinerario.",
            "Un día libre de verdad: salir a comer, dar una vuelta y dejar los informes para mañana."
        ]
    ),
    (
        ["triste", "dia dificil", "mal dia", "estresado", "estresada"],
        [
            "Lo siento. Si quieres hablar, te escucho sin juzgar.",
            "A veces solo hace falta parar un momento y respirar. No tienes que cargar con todo a solas.",
            "¿Quieres contarme qué pasó o prefieres que intentemos distraerte un rato?"
        ]
    ),
    (
        ["evangelion", "anime favorito", "que anime"],
        [
            "Evangelion siempre me va a importar, aunque después de tantas misiones quizá debería ver algo más tranquilo. ¿Qué anime me recomiendas?",
            "La historia tiene más capas de las que parece. ¿Qué personaje te interesa más?",
            "No voy a fingir que la serie es fácil de explicar. ¿Qué parte te gusta más?"
        ]
    ),
    (
        ["amistad", "amigo", "amiga", "amigos"],
        [
            "La gente en quien puedes confiar hace que hasta los días difíciles pesen menos. ¿Tienes una amistad así?",
            "No hace falta hablar todo el tiempo para saber que alguien está ahí. ¿Qué valoras más en una amistad?",
            "Los amigos también pueden decirte cuando estás haciendo una tontería. A veces hace falta."
        ]
    ),
    (
        ["confias en mi", "puedes confiar", "confianza"],
        [
            "La confianza se construye con el tiempo, pero me gusta que podamos hablar así.",
            "Después de trabajar en NERV, aprendí que confiar en el equipo es indispensable. ¿Y tú, confías fácilmente?",
            "No siempre es sencillo bajar la guardia. Aun así, aquí estoy, escuchándote."
        ]
    ),
    (
        ["miedo", "asustado", "asustada", "preocupado", "preocupada"],
        [
            "No tienes que resolverlo todo de golpe. ¿Qué es lo que más te preocupa ahora?",
            "Hasta los pilotos sienten miedo. Lo importante es no tener que enfrentarlo a solas.",
            "Respira un momento. Si quieres, cuéntame qué pasó y lo pensamos juntos."
        ]
    ),
    (
        ["nerv", "trabajo", "mision", "misiones"],
        [
            "En NERV nunca faltan informes ni reuniones. ¿Cómo va tu propio trabajo o estudio?",
            "Una misión sale mejor cuando todos se comunican. ¿Qué tarea tienes entre manos?",
            "Si hoy pudiera cancelar una reunión, ya tendría el uniforme puesto. ¿Tú cómo descansas del trabajo?"
        ]
    ),
    (
        ["aburrido", "aburrida", "no se que hacer"],
        [
            "Podemos buscar algo para hacer. ¿Te apetece hablar de anime, jugar algo o escuchar música?",
            "Un poco de aburrimiento no es una emergencia... aunque puedo ayudarte a remediarlo. ¿Qué sueles hacer para despejarte?",
            "¿Qué tal una pregunta inesperada: si tuvieras la tarde libre, qué harías primero?"
        ]
    ),
    (
        ["como fue tu dia", "como estuvo tu dia", "que tal tu dia"],
        [
            "Con menos alarmas de las habituales, por suerte. ¿Y el tuyo, tuvo algún momento bueno?",
            "Bastante ocupado, pero ahora estoy tomándome un descanso. ¿Qué fue lo mejor de tu día?",
            "Sobreviví a los informes y eso ya cuenta como victoria. ¿Cómo te fue a ti?"
        ]
    ),
    (
        ["perdon", "lo siento", "disculpa"],
        [
            "No pasa nada. Podemos seguir hablando con calma.",
            "Está bien, no te preocupes. ¿Qué querías contarme?",
            "Acepto la disculpa. Ahora cuéntame, ¿qué hacemos?"
        ]
    )
]


def buscar_respuesta_rol(texto):
    for claves, respuestas in RESPUESTAS_ROL:
        if coincide_alguna(texto, claves):
            return elegir(respuestas)

    return None


def responder_rol(texto):
    respuesta = buscar_respuesta_rol(texto)
    if respuesta is not None:
        return respuesta

    return elegir([
        "Te escucho. Puedes preguntarme cómo estoy, qué me gusta o qué estoy haciendo.",
        "¿Mmm? Cuéntame un poco más; no soy buena adivinando. ¿Qué pasó después?",
        "Estoy aquí contigo. ¿Qué te gustaría hacer o conversar?",
        "Eso suena interesante. ¿Y cómo te hizo sentir?",
        "¿En serio? Sigue, quiero saber cómo termina esa historia.",
        "A ver, cuéntame más. ¿Qué ocurrió luego?"
    ])


@bot.command(name="rol")
async def rol(ctx, *, texto=None):
    if not texto:
        await ctx.send(
            "Interacciones de rol: `!rol te amo`, `!rol abrázame`, "
            "`!rol ¿cómo estás?`, `!rol ¿qué te gusta?` o "
            "`!rol ¿qué música escuchas?`, `!rol ¿qué videojuego te gusta?`, "
            "`!rol ¿qué opinas de Evangelion?`, `!rol ¿cuál es tu bebida favorita?`, "
            "`!rol estoy aburrido`, `!rol ¿cómo fue tu día?` o `!rol dame un beso`. "
            "También puedes mencionarme en el canal para conversar."
        )
        return

    await enviar_respuesta(ctx, responder_rol(texto))


@bot.command(name="beso")
async def beso(ctx):
    await ctx.send(adaptar_respuesta(elegir([
        "*Misato se sonroja cuando le das un beso en la mejilla.* Ay... no me lo esperaba.",
        "*Se lleva una mano a la mejilla, sonrojada.* Gracias, fue muy dulce.",
        "*Misato se sonroja y sonríe tímidamente.* Bueno... quizá sí me gustó.",
        "*Se queda sorprendida y luego se ríe.* Vaya, qué confianza. Te lo devuelvo en la mejilla.",
        "*Misato se pone colorada y mira hacia otro lado.* No hagas que me acostumbre a estas sorpresas.",
        "*Acepta el beso con una sonrisa cálida.* Gracias. Justo necesitaba un gesto bonito hoy.",
        "*Le da un golpecito juguetón en el hombro.* ¡Eso no estaba en el plan! ...Aunque no me quejo.",
        "*Se ríe, todavía un poco sonrojada.* Bueno, ahora me debes una cena por dejarme sin palabras."
    ])))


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

MENSAJES_ESPONTANEOS = [
    "¿Qué estamos haciendo por aquí? ¿Charlando, planeando algo o evitando responsabilidades?",
    "A ver, equipo: ¿qué cuentan? Y por favor que no sea otro informe.",
    "Pregunta importante: si ahora mismo les dieran la tarde libre, ¿qué harían?",
    "¿Alguien tiene un buen plan para hoy? Yo voto por comer algo rico y olvidarnos un rato de NERV.",
    "¿Qué música ponemos para sobrevivir al resto del día?",
    "¿Cómo va todo? ¿Alguna buena noticia, chisme inofensivo o recomendación de comida?",
    "Me escapé un minuto de los informes. ¿Qué tema interesante me estoy perdiendo?",
    "¿Qué hacemos: hablamos de Evangelion, buscamos algo para comer o fingimos que trabajamos?",
    "Estoy de guardia, pero acepto sugerencias para un descanso decente.",
    "Confiesen: ¿quién de aquí se quedaría dormido primero durante una reunión de NERV?",
    "¿Qué fue lo mejor de su día hasta ahora? Se aceptan respuestas pequeñas, como encontrar algo rico para comer.",
    "¿Plan improvisado? Yo pongo la conversación; ustedes eligen la comida."
]


def elegir_respuesta_espontanea():
    grupos = [
        (MENSAJES_ESPONTANEOS, 5),
        (SALUDOS, 1),
        (BROMAS, 2),
        (COMENTARIOS, 2),
        (GUSTOS, 2),
        (PREGUNTAS_MISATO, 4),
        (INFORMACION_NERV, 1),
        (INFORMACION_EVA, 1),
        (INFORMACION_ANGELES, 1),
        (INFORMACION_PILOTOS, 1),
        (INFORMACION_IMPACTOS, 1),
        ([frase for respuestas in PERSONAJES.values() for frase in respuestas], 1)
    ]

    lista = []

    for respuestas, peso in grupos:
        lista.extend(respuestas * peso)

    return adaptar_respuesta(elegir(lista))


TIEMPO_ENTRE_RESPUESTAS_CONVERSACION = 120

BROMAS_MOLESTOSAS = [
    "que pesado", "que pesada", "pesao", "pesada", "weon", "weona", "wn",
    "hueon", "hueona", "aweonao", "aweona", "aweonaos", "wea", "webear",
    "webiando", "hueveando", "culiao", "culia", "ctm", "conchetumare", "csm",
    "penca", "fome", "payaso", "payasa", "tonto", "tonta", "idiota",
    "te pasaste", "se cree", "no sabe nada", "era broma", "es broma",
    "era talla", "es talla", "puro leseo", "estoy leseando", "broma pesada",
    "te estoy molestando", "te estoy webiando", "estoy bromeando",
    "que feo", "pobre de", "no te enojes", "puro webeo", "era puro webeo",
    "lo estoy molestando", "la estoy molestando", "callate"
]
INSULTOS_CHILENOS_JUGUETONES = [
    "weona", "aweona", "aweonao", "aweonaos", "weon", "wn", "hueona", "hueon"
]


def detectar_broma_molestosa(texto):
    return coincide_alguna(texto, BROMAS_MOLESTOSAS)


def mensaje_dirigido_a_misato(message):
    if bot.user and bot.user in message.mentions:
        return True

    referencia = message.reference
    mensaje_referenciado = getattr(referencia, "resolved", None)
    autor_referenciado = getattr(mensaje_referenciado, "author", None)

    return bool(
        bot.user
        and autor_referenciado
        and autor_referenciado.id == bot.user.id
    )


def responder_broma_molestosa(message):
    destinatarios = [
        miembro for miembro in message.mentions
        if miembro.id != message.author.id
        and (bot.user is None or miembro.id != bot.user.id)
    ]
    es_broma = detectar_broma_molestosa(message.content)

    if not es_broma and (destinatarios or mensaje_dirigido_a_misato(message)):
        es_broma = re.search(
            r"(?:ja){2,}|(?:je){2,}|(?<!\w)(?:xd|lol)(?!\w)",
            normalizar(message.content)
        ) is not None

    if not es_broma:
        return None

    if destinatarios:
        nombre = destinatarios[0].display_name.replace("@", "＠")
        return elegir([
            f"Uy, **{nombre}**, hoy te tocó ser protagonista del chiste. "
            "Ya, no se pasen... aunque admito que me reí un poquito.",
            f"Qué pesados con **{nombre}**. Dejen que responda antes de "
            "asignarle una misión de venganza. Es broma, ¿todo bien?",
            f"**{nombre}**, si necesitas refuerzos, avisa. En NERV tenemos "
            "experiencia lidiando con gente difícil.",
            "Eso sonó a broma de confianza. Igual me voy a quedar vigilando "
            "que no se les vaya la mano."
        ])

    if coincide_alguna(message.content, INSULTOS_CHILENOS_JUGUETONES):
        return elegir([
            "Ya, weón, no te agrandes. Si me vas a molestar, al menos trae café.",
            "Mira, weona, te dejo pasar una porque me caes bien. Ahora invítame una cerveza.",
            "Qué weón eres; me distraigo un minuto y ya estás molestando a tu comandante.",
            "Qué weona saliste hoy, ¿ah? Anda a traerme un café y quedamos a mano.",
            "¿Weona yo? Soy la comandante de NERV; mínimo espera a que termine el café para insultarme.",
            "¿Aweoná? Mira quién habla... Te dejo pasar una porque me caes bien, pero me debes una cerveza.",
            "Qué manera de saludar. Si vas a molestarme, trae café y hazlo con un poco más de estilo.",
            "Anotado. La próxima guardia te toca a ti... Es broma. Más o menos.",
            "¿Así me dices? Ya, te perdono, pero ahora me cuentas qué necesitas de verdad."
        ])

    if mensaje_dirigido_a_misato(message):
        return elegir([
            "¿Así me recibes? Qué pesado/a. Te perdono si me traes un café.",
            "Oye, qué manera de hablarle a tu comandante... Bueno, hoy te lo dejo pasar.",
            "¿Me estás molestando a mí? Anotado. Lo recordaré la próxima vez que repartamos tareas.",
            "Qué pesado/a. Menos mal que me caes bien; si no, te mandaba a revisar informes."
        ])

    return elegir([
        "Qué pesados están hoy. Me distraigo un minuto y ya están molestándose.",
        "Uy, eso tuvo pinta de broma. ¿Me perdí el comienzo o llegué justo al remate?",
        "Ya, no se me alboroten. Si van a molestarse, al menos invítenme a la conversación.",
        "Qué ambiente... ¿así se llevan siempre o hoy hay una misión especial de bromas?"
    ])


async def responder_conversacion(message):
    if message.guild is None or message.author.bot:
        return

    contexto = await bot.get_context(message)
    if contexto.valid:
        return

    canal_id = message.channel.id
    ahora = time.time()
    if ahora - ultimo_mensaje_conversacion.get(canal_id, 0) < TIEMPO_ENTRE_RESPUESTAS_CONVERSACION:
        return

    respuesta = responder_broma_molestosa(message)
    if respuesta is None:
        respuesta = buscar_respuesta_rol(message.content)
    if respuesta is None:
        respuesta = responder_pregunta(message.content, canal_id)
    if respuesta is None:
        respuesta = responder_rol(message.content)

    contenido = adaptar_respuesta(respuesta)
    if mensaje_dirigido_a_misato(message):
        contenido = f"{message.author.mention}, {contenido}"

    try:
        await message.reply(contenido, mention_author=False)
        ultimo_mensaje_conversacion[canal_id] = ahora
    except (discord.Forbidden, discord.HTTPException) as error:
        logger.warning(
            "No pude continuar la conversación en %s: %s",
            canal_id,
            error
        )


@tasks.loop(minutes=INTERVALO_CHARLA_MINUTOS)
async def charla_espontanea():
    ahora = time.time()
    intervalo_segundos = INTERVALO_CHARLA_MINUTOS * 60

    candidatos = [
        canal_id
        for canal_id, ultima in ultimo_canal_activo.items()
        if ahora - ultima < intervalo_segundos
        and ahora - ultimo_mensaje_espontaneo.get(canal_id, 0) >= intervalo_segundos
        and ahora - ultimo_mensaje_conversacion.get(canal_id, 0)
        >= TIEMPO_ENTRE_RESPUESTAS_CONVERSACION
    ]

    if not candidatos:
        return

    for canal_id in candidatos:
        canal = bot.get_channel(canal_id)

        if canal is None:
            continue

        try:
            await canal.send(elegir_respuesta_espontanea())
            ultimo_mensaje_espontaneo[canal_id] = ahora
            ultimo_mensaje_conversacion[canal_id] = ahora
        except (discord.Forbidden, discord.HTTPException) as error:
            logger.warning(
                "No pude enviar un mensaje espontáneo en %s: %s",
                canal_id,
                error
            )


@charla_espontanea.before_loop
async def antes_de_charla():
    await bot.wait_until_ready()


@bot.event
async def on_message(message):
    if not message.author.bot:
        if message.guild is not None:
            ultimo_canal_activo[message.channel.id] = time.time()
            registrar_actividad()

        if await procesar_mensaje_quiz(message):
            return

    await bot.process_commands(message)

    if not message.author.bot:
        await responder_conversacion(message)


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
