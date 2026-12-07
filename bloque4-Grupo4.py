# BLOQUE 4 - GRUPO 4 - Apartados 1 a 7 (V5)
# Se puede ejecutar con el botón de ejecutar/depurar (python bloque4-Grupo4.py):
# hace todas las consultas a las APIs y guarda los resultados y gráficos en Resultados_Bloque4.
# Para ver el dashboard interactivo del punto 7:  streamlit run bloque4-Grupo4.py
# 1. GIT: integrar este script y los bloques anteriores en el repositorio
# compartido, mediante ramas, commits y la integración del trabajo de cada miembro.
# Entregar el enlace real al repositorio. Este script no sustituye ese trabajo.
#
# 2. DOCUMENTACIÓN DE LA API
# https://www.football-data.org/documentation/quickstart
# https://docs.football-data.org/general/v4/policies.html
# URL base: https://api.football-data.org/v4
# GET /competitions/{codigo}/teams?season=AAAA: equipos de una competición.
# GET /teams/{id}: ficha del equipo, con plantilla de la temporada actual.
# Parámetro season: año de inicio de la temporada.
# Respuesta JSON: season, teams, name, shortName, squad, id, dateOfBirth.
# Autenticación: X-Auth-Token. Plan gratuito: 10 consultas/minuto;
# cobertura de temporadas y plantillas limitada. No se necesita paginar teams.
# Se consulta por competición para obtener muchos jugadores de una sola vez.
# Las plantillas pueden ser actuales: sirven para fechas de nacimiento,
# pero no acreditan por sí solas el club durante el Mundial 2026.

import os
import time
from datetime import datetime
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
import pandas as pd
import plotly.express as px
import streamlit as st

URL = 'https://api.football-data.org/v4'
# Token de football-data.org. Si existe la variable de entorno FOOTBALL_DATA_TOKEN se usa esa;
# si no, el del grupo escrito aquí, para que el script funcione sin configurar nada.
TOKEN_GRUPO = 'a7c9bfdcc74040f495bb6ce7ebc0103b'
TOKEN = os.environ.get('FOOTBALL_DATA_TOKEN', TOKEN_GRUPO)

HEADERS = {'X-Auth-Token': TOKEN, 'Accept': 'application/json'}

# Todos los resultados se guardan en una carpeta junto al script.
BASE = os.path.dirname(os.path.abspath(__file__))
RESULTADOS = os.path.join(BASE, 'Resultados_Bloque4')
os.makedirs(RESULTADOS, exist_ok=True)

def ruta(nombre):
    return os.path.join(RESULTADOS, nombre)

# Técnicas de las diapositivas 9, 14, 17, 18, 19 y 23 de HTTP y APIs.
def consultar(endpoint, parametros):
    for intento in range(2):
        try:
            r = requests.get(URL + endpoint, params=parametros, headers=HEADERS, timeout=10)
            time.sleep(6.5)  # menos de 10 peticiones por minuto
            if r.status_code == 429:
                espera = r.headers.get('Retry-After', '60')
                time.sleep(max(60, int(espera)) if espera.isdigit() else 60)
                continue
            if r.status_code in [500, 502, 503]:
                time.sleep(10 * (intento + 1))
                continue
            r.raise_for_status()
            if 'application/json' not in r.headers.get('Content-Type', ''):
                return {}
            datos = r.json()
            if datos.get('error') or datos.get('message'):
                print('Error de API:', endpoint, datos)
                return {}
            return datos
        except (requests.exceptions.RequestException, ValueError) as e:
            print('Consulta no disponible:', endpoint, parametros, e)
            return {}
    return {}

# Población del análisis: todos los jugadores del Bloque 1 (no solo los localizados).
jugadores = pd.read_excel(os.path.join(BASE, 'jugadoresWC2026.xlsx'))
N = len(jugadores)
if N == 0:
    raise SystemExit('El Excel de jugadores está vacío.')
print('Población:', N, 'jugadores;', jugadores['seleccion_nacional'].nunique(), 'selecciones')

# Normalizar mayúsculas, acentos y espacios para cruzar nombres.
# No se inventan coincidencias por parecido ni se unen homónimos sin revisar.
def normalizar(serie):
    return (serie.fillna('').astype(str).str.normalize('NFKD')
            .str.replace('[\u0300-\u036f]', '', regex=True).str.lower().str.strip()
            .str.replace(r'[^\w\s]', ' ', regex=True).str.replace(r'\s+', ' ', regex=True).str.strip())

# Quitar solo siglas habituales en los extremos; no eliminar partes del nombre.
def normalizar_club(serie):
    return (normalizar(serie).str.replace(r'^(?:(?:fc|cf|afc|sc|ac|as|sv|vfb|vfl|tsg|rc|cd|ud) )+', '', regex=True)
            .str.replace(r'(?: (?:fc|cf|afc|sc|ac|as|sv|rc|cd|ud|sad))+$', '', regex=True)
            .str.replace(r'\butd\b', 'united', regex=True).str.strip())

# Variantes de nombres de selecciones, sin modificar los datos originales.
def normalizar_seleccion(serie):
    return normalizar(serie).replace({'united states': 'usa', 'united states of america': 'usa',
        'iran': 'ir iran', 'korea republic': 'south korea', 'republic of korea': 'south korea',
        'turkey': 'turkiye', 'czech republic': 'czechia', 'cape verde': 'cabo verde',
        'ivory coast': 'cote d ivoire', 'dr congo': 'congo dr', 'congo democratic republic': 'congo dr',
        'bosnia herzegovina': 'bosnia and herzegovina'})

# Variante abreviada: solo se acepta dentro de la misma selección o club.
def nombre_compatible(a, b):
    x, y = a.split(), b.split()
    if not x or not y:
        return False
    if len(x) > len(y):
        x, y = y, x
    if len(x) == 1:
        return len(x[0]) >= 4 and x[0] in y
    # Apellido completo y nombres presentes o abreviados por inicial.
    return x[-1] in y and all(p in y or (len(p) == 1 and any(q.startswith(p) for q in y)) for p in x[:-1])

ligas = {'PD': 'La Liga', 'PL': 'Premier League', 'BL1': 'Bundesliga',
         'SA': 'Serie A', 'FL1': 'Ligue 1'}
# Tres ligas adicionales gratuitas para confirmar algunos casos de otras ligas.
otras = {'PPL': 'Otras ligas', 'DED': 'Otras ligas', 'ELC': 'Otras ligas'}
orden = list(ligas.values()) + ['Otras ligas', 'Sin determinar']
filas = []
clubes = []

# Se conservan por separado las plantillas y los clubes de la temporada solicitada.
# Si no hay datos históricos, la consulta actual solo aporta fechas de nacimiento.
def obtener(codigo, liga, temporada):
    endpoint = '/competitions/' + codigo + '/teams'
    datos = consultar(endpoint, {'season': temporada})
    historico = str((datos.get('season') or {}).get('startDate', ''))[:4] == str(temporada)
    equipos = datos.get('teams') or []
    if not equipos:
        datos = consultar(endpoint, {})
        equipos = datos.get('teams') or []
        historico = False
    con_plantilla = 0
    for equipo in equipos:
        nombre = equipo.get('name')
        corto = equipo.get('shortName')
        if historico and codigo != 'WC':
            for alias in [nombre, corto]:
                if alias:
                    clubes.append({'club': alias, 'liga': liga, 'id_equipo': equipo.get('id')})
        plantilla = equipo.get('squad') or []
        # Solo en el Mundial se intenta una consulta por equipo si falta su plantilla.
        if not plantilla and codigo == 'WC' and equipo.get('id') is not None:
            ficha = consultar('/teams/' + str(equipo['id']), {})
            plantilla = ficha.get('squad') or []
        if plantilla:
            con_plantilla += 1
        for j in plantilla:
            filas.append({'id_api': j.get('id'), 'nombre': j.get('name'),
                          'fecha': j.get('dateOfBirth'), 'competicion': codigo,
                          'equipo': nombre, 'equipo_corto': corto, 'liga_api': liga})
    print(codigo, ': equipos', len(equipos), '| con plantilla', con_plantilla,
          '| temporada de equipos confirmada:', historico)

obtener('WC', 'Selección', 2026)
for codigo in ligas:
    obtener(codigo, ligas[codigo], 2025)
for codigo in otras:
    obtener(codigo, otras[codigo], 2025)
api = pd.DataFrame(filas, columns=['id_api', 'nombre', 'fecha', 'competicion',
                                   'equipo', 'equipo_corto', 'liga_api']).drop_duplicates()
clubes = pd.DataFrame(clubes, columns=['club', 'liga', 'id_equipo']).drop_duplicates()
api['clave'] = normalizar(api['nombre'])
api['equipo_clave'] = normalizar(api['equipo'])
api['corto_clave'] = normalizar(api['equipo_corto'])
clubes['clave'] = normalizar_club(clubes['club'])
api['club_clave'] = normalizar_club(api['equipo'])
api['club_corto'] = normalizar_club(api['equipo_corto'])
api['seleccion_clave'] = normalizar_seleccion(api['equipo'])
api['seleccion_corta'] = normalizar_seleccion(api['equipo_corto'])
jugadores['clave'] = normalizar(jugadores['nombre_jugador'])
jugadores['club_clave'] = normalizar_club(jugadores['club_jugador'])
jugadores['seleccion_clave'] = normalizar_seleccion(jugadores['seleccion_nacional'])
api.to_csv(ruta('04_jugadores_api.csv'), index=False)

# 3. FECHAS DE NACIMIENTO
# Un mismo futbolista puede aparecer en varias plantillas. Si hay homónimos,
# se exige una coincidencia por club o selección; si sigue siendo ambigua, se omite.
jugadores['id_api'] = None
jugadores['fecha_nacimiento'] = None
jugadores['tipo_coincidencia'] = 'Sin identificar'
for i in jugadores.index:
    nombre = jugadores.loc[i, 'clave']
    club = jugadores.loc[i, 'club_clave']
    seleccion = jugadores.loc[i, 'seleccion_clave']
    if not nombre:
        continue
    contexto = api[api['id_api'].notna() & (((api['competicion'] != 'WC') & (club != '') &
                   ((api['club_clave'] == club) | (api['club_corto'] == club))) |
                   ((api['competicion'] == 'WC') & (seleccion != '') &
                   ((api['seleccion_clave'] == seleccion) | (api['seleccion_corta'] == seleccion))))]
    candidatos = contexto[contexto['clave'] == nombre]
    tipo = 'Exacta con contexto'
    if candidatos.empty:
        # Un nombre abreviado solo se busca dentro del contexto conocido.
        candidatos = contexto[contexto['clave'].apply(lambda n: nombre_compatible(nombre, n)).astype(bool)]
        tipo = 'Abreviada con contexto (revisar)'
    if candidatos.empty and len(nombre.split()) > 1 and (jugadores['clave'] == nombre).sum() == 1:
        candidatos = api[(api['clave'] == nombre) & api['id_api'].notna()]
        tipo = 'Exacta sin contexto (revisar)'
    if candidatos['id_api'].nunique() == 1:
        identificador = candidatos['id_api'].iloc[0]
        jugadores.loc[i, 'id_api'] = identificador
        jugadores.loc[i, 'tipo_coincidencia'] = tipo
        fechas = api[api['id_api'] == identificador]['fecha'].dropna().drop_duplicates()
        if len(fechas) == 1:
            jugadores.loc[i, 'fecha_nacimiento'] = fechas.iloc[0]
# No asignar el mismo ID a dos registros distintos del Excel sin revisión.
duplicados = jugadores['id_api'].notna() & jugadores['id_api'].duplicated(keep=False)
jugadores.loc[duplicados, ['id_api', 'fecha_nacimiento']] = None
jugadores.loc[duplicados, 'tipo_coincidencia'] = 'ID duplicado (sin identificar)'
print('Tipos de coincidencia:\n', jugadores['tipo_coincidencia'].value_counts())
jugadores['fecha_nacimiento'] = pd.to_datetime(jugadores['fecha_nacimiento'], errors='coerce')
jugadores['mes'] = jugadores['fecha_nacimiento'].dt.month
validos = jugadores['mes'].notna().sum()
print(f'Cobertura de nacimientos: {validos}/{N} ({100 * validos / N:.1f} %)')
meses = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
if validos > 0:
    nacimientos = jugadores.groupby('mes').size().reindex(range(1, 13), fill_value=0).reset_index(name='jugadores')
    nacimientos['mes'] = meses
    nacimientos['porcentaje'] = 100 * nacimientos['jugadores'] / validos
    px.bar(nacimientos, x='mes', y='jugadores', text='jugadores', hover_data=['porcentaje'],
           title=f'Mes de nacimiento: {validos} de {N} jugadores').write_html(ruta('04_3_nacimientos.html'))
    primero = nacimientos.iloc[:3]['jugadores'].sum()
    ultimo = nacimientos.iloc[9:]['jugadores'].sum()
    print(f'Enero-marzo: {100 * primero / validos:.1f} %; octubre-diciembre: {100 * ultimo / validos:.1f} %')
    if primero > ultimo:
        print('En los casos conocidos hay más nacidos en el primer trimestre que en el último.')
    elif primero < ultimo:
        print('En los casos conocidos hay menos nacidos en el primer trimestre que en el último.')
    else:
        print('Los dos trimestres tienen el mismo recuento en los casos conocidos.')
    print('La distribución no prueba causalidad ni éxito individual; falta una población de comparación.')
else:
    print('No hay fechas válidas para extraer conclusiones.')

# 4. GRANDES LIGAS
# Se cruzan los jugadores extraídos de las plantillas con los del Mundial.
# Para estimar la liga durante el Mundial se usa su club del Bloque 1 y
# los equipos de la temporada 2025/26 confirmada por la API, no los traspasos actuales.
jugadores['liga'] = 'Sin determinar'
jugadores['coincide_plantilla'] = False
for i in jugadores.index:
    club = jugadores.loc[i, 'club_clave']
    posibles = clubes[(clubes['clave'] == club) & (clubes['clave'] != '')]
    if posibles['id_equipo'].nunique() == 1 and posibles['liga'].nunique() == 1:
        jugadores.loc[i, 'liga'] = posibles['liga'].iloc[0]
    id_api = jugadores.loc[i, 'id_api']
    if pd.notna(id_api):
        candidatos = api[(api['id_api'] == id_api) & api['competicion'].isin(list(ligas))]
        jugadores.loc[i, 'coincide_plantilla'] = len(candidatos) > 0
print('Coincidencias directas con plantillas API de grandes ligas (no necesariamente históricas):',
      jugadores['coincide_plantilla'].sum())
for codigo in ligas:
    ids = api[api['competicion'] == codigo]['id_api'].dropna()
    print(ligas[codigo], '- coincidencias directas:', jugadores['id_api'].isin(ids).sum())
# También se distingue entre convocados y quienes jugaron algún partido.
recuento = jugadores.groupby('liga').size().reindex(orden, fill_value=0).reset_index(name='jugadores')
recuento['porcentaje'] = 100 * recuento['jugadores'] / N
print(recuento.to_string(index=False))
print('Jugadores que disputaron partidos:', jugadores[jugadores['partidos_jugados'] > 0].groupby('liga').size())
px.bar(recuento, x='liga', y='jugadores', color='liga', text='jugadores',
       title='Liga del club registrado en el Mundial (estimación)').write_html(ruta('04_4_ligas.html'))
distribucion = jugadores.groupby(['seleccion_nacional', 'liga']).size().reset_index(name='jugadores')
px.bar(distribucion, x='seleccion_nacional', y='jugadores', color='liga', barmode='stack',
       category_orders={'liga': orden}, title='Distribución de ligas por selección').write_html(ruta('04_4_selecciones.html'))

cinco = jugadores['liga'].isin(list(ligas.values())).sum()
desconocidos = (jugadores['liga'] == 'Sin determinar').sum()
minimo = 100 * cinco / N
maximo = 100 * (cinco + desconocidos) / N
comparacion = pd.DataFrame({'mundial': ['2018', '2022', '2026'],
                            'porcentaje': [100 * 385 / 736, 100 * 417 / 831, minimo]})
px.bar(comparacion, x='mundial', y='porcentaje', text=comparacion['porcentaje'].round(2),
       range_y=[0, 100], title='Grandes ligas: 2026 muestra el mínimo confirmado').write_html(ruta('04_4_comparacion.html'))
print(f'2026: entre {minimo:.2f} % y {maximo:.2f} % según los casos sin determinar.')
if minimo > 100 * 417 / 831:
    print('La proporción de grandes ligas supera la de 2022 incluso en el escenario mínimo.')
elif maximo < 100 * 417 / 831:
    print('La proporción es inferior a la de 2022 incluso en el escenario máximo.')
else:
    print('Los datos desconocidos impiden asegurar el sentido del cambio respecto a 2022.')
if cinco > 0:
    print('Liga con más jugadores clasificados:', recuento[recuento['liga'].isin(list(ligas.values()))]
          .sort_values('jugadores', ascending=False).iloc[0]['liga'])

# Representatividad (V5): revisar si faltan datos sobre todo en ciertas selecciones.
# Una cobertura alta no garantiza ausencia de sesgo; no se imputan los desconocidos.
jugadores['fecha_disponible'] = jugadores['mes'].notna()
jugadores['liga_disponible'] = jugadores['liga'] != 'Sin determinar'
print(f'Cobertura ligas: {100 * (N - desconocidos) / N:.1f} %')
for columna in ['seleccion_nacional', 'posicion']:
    cobertura = 100 * jugadores.groupby(columna)[['fecha_disponible', 'liga_disponible']].mean()
    print('Cobertura (%) por', columna, ':\n', cobertura.round(1).to_string())
    cobertura.to_csv(ruta('04_cobertura_' + columna + '.csv'))
print('Revisar las coberturas por grupo antes de generalizar las conclusiones.')
jugadores.to_csv(ruta('04_resultados_jugadores.csv'), index=False)

print('Archivos guardados en:', RESULTADOS)


# 5. DOCUMENTACIÓN DE LA API DE OPENSTREETMAP
# https://wiki.openstreetmap.org/wiki/API_v0.6
# La API v0.6 sirve para leer y editar elementos del mapa (nodos, vías, relaciones)
# a partir de su id, pero no permite buscar un lugar por su nombre.
# Para pasar de un nombre a coordenadas OpenStreetMap usa su buscador, Nominatim,
# que trabaja sobre los mismos datos:
# https://nominatim.org/release-docs/latest/api/Search/
# URL: https://nominatim.openstreetmap.org/search
# Parámetros que usamos:
#   q       -> texto a buscar (p. ej. "Estadio Azteca, Mexico City")
#   format  -> json, para leer la respuesta con r.json()
#   limit   -> número máximo de resultados (nos basta con 1)
# Respuesta: una lista de lugares; cada uno trae lat, lon (como texto),
# display_name, class y type. Si no encuentra nada devuelve una lista vacía.
# Normas de uso (https://operations.osmfoundation.org/policies/nominatim/):
# no necesita clave, pero hay que mandar un User-Agent que nos identifique y
# hacer como máximo 1 petición por segundo. Los datos son de OpenStreetMap (citar la fuente).

URL_NOMINATIM = 'https://nominatim.openstreetmap.org/search'
ENTRADA = ruta('04_6_estadios.xlsx')
SALIDA = ruta('04_6_estadios_coordenadas.xlsx')

# Sesión con User-Agent y reintentos, como en la clase de APIs
sesion = requests.Session()
sesion.headers.update({'User-Agent': 'proyecto-mundial2026-imat/1.0 (uso docente, Comillas ICAI)'})
reintentos = Retry(total=3, backoff_factor=1, status_forcelist=[429, 500, 502, 503, 504])
sesion.mount('https://', HTTPAdapter(max_retries=reintentos))


def buscar(texto):
    """Pide a Nominatim el texto y devuelve (lat, lon, nombre en OSM) o None si no lo encuentra."""
    r = sesion.get(URL_NOMINATIM, params={'q': texto, 'format': 'json', 'limit': 1}, timeout=10)
    r.raise_for_status()
    time.sleep(1)  # máximo 1 petición por segundo
    resultados = r.json()
    if len(resultados) == 0:
        return None
    lugar = resultados[0]
    return float(lugar['lat']), float(lugar['lon']), lugar['display_name']


# 6. Función que parte de un Excel con nombres de estadios y añade su latitud y longitud
def coordenadas_estadios(fichero):
    df = pd.read_excel(fichero)

    # Los nombres del Mundial son tipo "Mexico City Stadium (Estadio Azteca)":
    # el nombre real va entre paréntesis, así que lo sacamos con una expresión regular.
    # Si no hay paréntesis nos quedamos con el nombre tal cual.
    df['nombre_real'] = df['estadio'].str.extract(r'\((.+)\)', expand=False)
    df['nombre_real'] = df['nombre_real'].fillna(df['estadio'])

    latitudes = []
    longitudes = []
    nombres_osm = []
    for i in df.index:
        nombre = df.loc[i, 'nombre_real']
        # Si el Excel trae la ciudad, la añadimos para no confundir estadios con el mismo nombre
        if 'ciudad' in df.columns and pd.notna(df.loc[i, 'ciudad']):
            texto = nombre + ', ' + df.loc[i, 'ciudad']
        else:
            texto = nombre

        try:
            resultado = buscar(texto)
            # Segundo intento solo con el nombre del estadio
            if resultado is None and texto != nombre:
                resultado = buscar(nombre)
        except requests.exceptions.RequestException as e:
            print('Error consultando', texto, ':', e)
            resultado = None

        if resultado is None:
            print('No encontrado:', texto)
            latitudes.append(None)
            longitudes.append(None)
            nombres_osm.append(None)
        else:
            print('OK:', texto, '->', resultado[0], resultado[1])
            latitudes.append(resultado[0])
            longitudes.append(resultado[1])
            nombres_osm.append(resultado[2])

    df['lat'] = latitudes
    df['lon'] = longitudes
    df['nombre_osm'] = nombres_osm
    # Guardamos cuándo se extrajeron los datos, porque vienen de una API
    df['extraido_en'] = datetime.now().isoformat(timespec='seconds')
    return df


# Excel de entrada con los 16 estadios distintos de partidosWC26.xlsx (Bloque 1)
partidos = pd.read_excel(os.path.join(BASE, 'partidosWC26.xlsx'))
lista_estadios = partidos[['estadio', 'ciudad_partido', 'pais_partido']].drop_duplicates()
lista_estadios = lista_estadios.rename(columns={'ciudad_partido': 'ciudad', 'pais_partido': 'pais'})
lista_estadios.to_excel(ENTRADA, index=False)

# Igual que con football-data: si ya tenemos las coordenadas no repetimos las consultas
if os.path.exists(SALIDA):
    estadios = pd.read_excel(SALIDA)
else:
    estadios = coordenadas_estadios(ENTRADA)
    # Comprobación: todos los estadios deberían caer dentro de Norteamérica
    fuera = estadios[(estadios['lat'] < 10) | (estadios['lat'] > 60) |
                     (estadios['lon'] < -130) | (estadios['lon'] > -60)]
    if len(fuera) > 0:
        print('Revisar, coordenadas fuera de Norteamérica:\n', fuera[['estadio', 'lat', 'lon']])
    estadios.to_excel(SALIDA, index=False)
print('Estadios con coordenadas:', estadios['lat'].notna().sum(), 'de', len(estadios))


# 7. DASHBOARD: mapa de Norteamérica con una burbuja por estadio
st.set_page_config(page_title='Estadios del Mundial 2026', layout='wide')
st.title('Estadios del Mundial 2026')

# Goles de cada partido (sin contar los penaltis de la tanda)
partidos['goles'] = partidos['marcador_local'] + partidos['marcador_visitante']

# Selector de ronda en la barra lateral, ordenado como avanza el torneo
st.sidebar.header('Filtros')
orden_rondas = ['Grupos', 'Dieciseisavos', 'Octavos', 'Cuartos', 'Semifinales', 'Tercer puesto', 'Final']
ronda = st.sidebar.selectbox('Ronda', ['Todas'] + orden_rondas)

if ronda == 'Todas':
    vista = partidos
else:
    vista = partidos[partidos['ronda'] == ronda]

# Partidos y goles por estadio en la ronda elegida
resumen = vista.groupby('estadio').agg(partidos=('index_partido', 'count'),
                                       goles=('goles', 'sum')).reset_index()
resumen['goles_por_partido'] = (resumen['goles'] / resumen['partidos']).round(2)

# Añadimos las coordenadas de OpenStreetMap
mapa = resumen.merge(estadios[['estadio', 'ciudad', 'pais', 'lat', 'lon']], on='estadio', how='left')
sin_coordenadas = mapa['lat'].isna().sum()
mapa = mapa.dropna(subset=['lat', 'lon'])

c1, c2, c3 = st.columns(3)
c1.metric('Partidos', int(mapa['partidos'].sum()))
c2.metric('Goles', int(mapa['goles'].sum()))
c3.metric('Estadios', len(mapa))

if sin_coordenadas > 0:
    st.warning(f'{sin_coordenadas} estadios no tienen coordenadas y no salen en el mapa.')

# Burbuja en cada estadio: tamaño = partidos jugados, color = goles marcados
fig = px.scatter_map(mapa, lat='lat', lon='lon', size='partidos', color='goles',
                     hover_name='estadio',
                     hover_data={'ciudad': True, 'partidos': True, 'goles': True,
                                 'goles_por_partido': True, 'lat': False, 'lon': False},
                     color_continuous_scale='YlOrRd', size_max=40,
                     center={'lat': 35, 'lon': -98}, zoom=2.6, height=600,
                     map_style='carto-positron',
                     title=f'Partidos y goles por estadio ({ronda})')
st.plotly_chart(fig, use_container_width=True)
# También se guarda como HTML, para verlo aunque se ejecute sin Streamlit
fig.write_html(ruta('04_7_mapa_estadios.html'))

st.subheader('Datos por estadio')
st.dataframe(mapa.sort_values('partidos', ascending=False), use_container_width=True)

st.caption('Coordenadas: © colaboradores de OpenStreetMap (Nominatim).')