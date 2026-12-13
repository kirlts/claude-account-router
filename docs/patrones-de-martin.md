# Patrones de Martín (biblioteca de gestión UCM)

Origen: los 158 mensajes de Martín en la sesión del 07 y 08 de diciembre de 2026, agrupados por causa. Van ordenados por las veces que los repitió. La fuente completa, con cobertura y contraejemplos, está en ~/.cache/claude-tmp/patrones/PATRONES-CANDIDATOS.md.

Cada ficha tiene cinco campos. Cuándo: el momento en que aplica. Haz: la conducta. Prueba: la comprobación antes de actuar. Cita: lo que dijo, textual. Veces: los turnos en que lo repitió. Una ficha no se interpreta ni se suaviza: se cumple. Ningún control programático lee mi texto (regla del 18-11). La prueba es mía y mide estado o relee el borrador.

## Decisiones de gestión sobre lo que Martín no dejó resuelto
- Orden entre prioridades: primero el alta de pacientes en Traumasoft (P-06). La publicación en 20 minutos (P-03) corre en paralelo y no se abandona. Meta, reenvío y recuperación por IA van antes que la pantalla de CRM.
- Términos técnicos (P-18): al chat con Martín, palabras de producto y nunca números de PR. El término estándar en inglés vale para ejecución, bitácoras y documentos técnicos.
- Resumen al volver (P-17) y avances concretos (P-21): sin que él pregunte, solo hechos comprobados. Si pregunta «qué ha pasado», la vista completa en frases cortas.
- Complejidad no básica (P-13): se deriva al gestor (documento vigente, secciones 6 y 9; hecho cerrado con Martín).
- «Subsanado» antes de la reunión (P-04): se dice solo con medición en UCM real; sin medir se dice «sin medir» y se mide.
- Destino de estos patrones: archivo versionado en el repositorio (no la base de conocimiento).
- Vigentes desde las 22:41 del 08-12: máximo 5 subagentes en ejecución y 1 en gestión. Gasto hasta 100 USD esta noche. De 15 pruebas, pasan las 15.

## P-01 Plan y prioridades vigentes
- Cuándo: Al empezar un turno de trabajo, al ordenar algo a ejecución, tras una compactación, al responder «¿cómo va el plan?» y al elegir qué sigue.
- Haz: Mantener una lista numerada de prioridades con su estado: sin empezar, en curso, servido, medido o bloqueado con causa medida. Ordenar todo el trabajo por ella. Lo que Martín fijó: el plan de ayer sigue vigente. Reenvío de mensajes, Meta y recuperación por IA del robot van antes que la pantalla de CRM. La publicación en 20 minutos es prioridad 0. Dar de alta a un paciente pesa más que cualquier otra cosa. Al responder sobre el plan, decir qué ítems están hechos, cuáles faltan y cuál sigue.
- Prueba: 1) `cat ~/.cache/claude-tmp/cola-ucm.md` y el archivo de compromisos de la sesión. 2) Contar ítems por prioridad y estado con `grep -c`. 3) Comprobar que lo que se está ejecutando corresponde al ítem sin empezar de menor número, salvo bloqueo con causa medida.
- Cita: «¿no se supone que estaba siguiendo un plan con prioridades? ¿Acaso ese plan mintió o simplemente lo olvidaste?» (T129, 08-12 20:29)
- Veces: 22 turnos
- Ámbito: universal

## P-02 Lectura completa de las fuentes nombradas
- Cuándo: Martín nombra una fuente (reunión, transcripción, informe, carpeta, documento) o dice «anda a ver», «lee todo», «vuelve a leer». También antes de responder algo que depende de una fuente ya nombrada.
- Haz: Leer cada fuente nombrada hasta el final antes de responder, incluida la transcripción de la propia sesión cuando hubo compactaciones. Si la fuente es larga, repartirla entre los subagentes permitidos y confirmar que cada parte volvió. Decir en la respuesta qué se leyó y qué cambió en el trabajo por eso.
- Prueba: 1) Listar las rutas y reuniones que Martín nombró en sus últimos mensajes y correr `wc -l` sobre cada una. 2) Anotar en el archivo de compromisos «fuente | líneas totales | leído hasta la línea N». 3) Si N es menor que el total, no responder todavía.
- Cita: «Tienes que leerlas todas. No puedo creer que te tenga que decir esto» (T125, 08-12 20:20)
- Veces: 20 turnos
- Ámbito: universal

## P-03 Tiempo de publicación a producción
- Cuándo: Al terminar un cambio, al dar una hora en que algo se ve en UCM, al responder «¿ya bajó de 20 minutos?». También cuando una publicación falla.
- Haz: Medir el tiempo desde que el cambio queda etiquetado hasta que el commit está servido en producción, por etapa y con hora de reloj. Si una publicación falla, detener el trabajo nuevo de ejecución hasta arreglar la causa. Mientras no se midan 20 minutos o menos, la publicación sigue en prioridad 0. La meta sigue en 10. Darle a Martín una sola cifra: la que espera quien ve el cambio en UCM. La vía de urgencia existe y está documentada. Se usa solo con urgencia real o con su orden. Seguir el plan de infraestructura de despliegue que dejó en el escritorio.
- Prueba: 1) `date` y la hora de fusión del cambio (`gh pr view <n> --json mergedAt`) contra el commit servido que informa el health del motor. 2) Anotar la resta por etapa en la bitácora. 3) `tail ~/.cache/okos/urgent-uses.jsonl` y confirmar que cada uso de la vía de urgencia tiene una orden de Martín.
- Cita: «si la publicación falla una vez más, se vuelve la prioridad 0» (T104, 08-12 15:05)
- Veces: 16 turnos
- Ámbito: UCM/OKOS

## P-04 Estado hecho y no hecho para presentar
- Cuándo: Antes de una reunión de Martín con UCM o con su jefe; cuando pregunta «¿cómo vamos?»; al cerrar un tramo del día.
- Haz: Abrir con la frase que Martín puede decir hoy. Debajo, lo hecho y lo no hecho, medido contra los dos informes de hallazgos y contra las reuniones del día anterior. No solo los nueve hallazgos. Separar tres estados por ítem: medido en UCM real, medido solo en Prod Test, fusionado sin medir. Incluir lo que se ve mañana: Meta, reenvío, correos y recuperación por IA del robot.
- Prueba: 1) Contar las filas del estado: nueve del informe 1, puntos del informe 2 e ítems de las reuniones. 2) Cada fila «medido en UCM real» lleva hora, mensaje, Trip y Leg sacados de `tenant_ucm` con `gq.py`. 3) Comprobar con `ls -l` que VEREDICTOS-UCM-07-12.md es posterior a la última medición.
- Cita: «no ha sido capaz de decirme que los 9 hallazgos del informe 1 y todos los hallazgos del informe 2 están subsanados salvo por lo del correo» (T15, 07-12 14:57)
- Veces: 16 turnos
- Ámbito: UCM/OKOS

## P-05 Contexto para el modelo en vez de listas de frases
- Cuándo: El agente o el lector no entiende un caso (fecha, hora, urgencia, tono, aviso emergente). Aparece la tentación de agregar una lista de frases, un umbral o una regla fija.
- Haz: Resolver dándole contexto al modelo. Qué decide el dato y por qué importa. El estado del proceso. La historia útil de la conversación. Las reglas vigentes y los parámetros de la ejecución. Agregar la instrucción de preguntar cuando la ambigüedad es real («las 4» sin AM ni PM, «7 del 12»). Medir antes y después con casos reales. Para la razón de escalada y el robot, entregar todo el contexto de la ejecución.
- Prueba: 1) `git diff` del cambio con `grep` de listas de frases o palabras que decidan sobre texto de clientes: debe dar cero. 2) Confirmar que el cambio vive en descripciones de campos o prompts del espacio y que la línea base medida está guardada. 3) Correr los casos de la línea base sin robot y comparar.
- Cita: «Date cuenta de que una persona podría escribir urgente de muchas formas.» (T84, 08-12 11:14)
- Veces: 14 turnos
- Ámbito: UCM/OKOS

## P-06 Recuperación por IA del robot web
- Cuándo: Un fallo del robot en un paso, una mención del robot o de su pantalla de ejecución. También antes de decir que el robot funciona.
- Haz: Cuando un paso falla por algo ajeno al negocio (aviso emergente, cambio de página), la IA entra de inmediato. Recibe la captura, los pasos ejecutados y los que faltan, y todos los parámetros de entrada. Corrige el guión (por ejemplo, cierra el aviso) y deja el arreglo guardado. Si no puede, escala con la razón escrita desde lo que vio. Recibe también lo que ya arregló en la misma ejecución. La pantalla de ejecución muestra que la IA resuelve: su contexto, la captura, qué hizo y cuántas llamadas, sin texto cortado ni elementos desalineados. Se prueba recreando el caso real y contra la página de avisos aleatorios de Recursos internos.
- Prueba: 1) Consulta de las últimas 24 horas en `public.ui_automation_runs`: contar corridas por estado y por paso de falla. 2) Provocar una alta en Prod Test y comprobar que llega a Trip y Leg. 3) Captura de la pantalla de la corrida con el navegador headless y comprobar que aparece la fila de la IA.
- Cita: «lo que debería haber pasado es que la inteligencia artificial haya entrado a ese paso que falló de inmediato» (T40, 07-12 17:33)
- Veces: 14 turnos
- Ámbito: UCM/OKOS

## P-07 Afirmación con medición y autoría
- Cuándo: Antes de escribir «resuelto», «subsanado», «aprobado», «funciona», «vigente» o de atribuir una prueba o un efecto a alguien.
- Haz: Cada afirmación de estado lleva su medición: hora, espacio (UCM real o Prod Test), mensaje, Trip y Leg o la consulta. Lleva también quién ejecutó la acción, la sesión o Martín y UCM. Sin medición se dice «sin medir» y se mide. Comparar la hora de la prueba con la hora de servicio del arreglo antes de decir «vigente». Verificar con fuente las cifras que se den.
- Prueba: 1) Buscar en `public.app_logs`, `tenant_ucm.messages` o `ui_automation_runs` la fila que respalda cada afirmación. 2) Comparar la hora de esa fila con la hora de servicio del arreglo (health del motor). 3) Anotar el número de teléfono o la sesión que envió el mensaje de prueba.
- Cita: «Pero eso lo hiciste tú. Tú hiciste esta prueba.» (T100, 08-12 14:37)
- Veces: 13 turnos
- Ámbito: universal

## P-08 Depuración de planes por sí o no
- Cuándo: Al construir o tocar la página de depuración de planes y al recibir sus decisiones o comentarios.
- Haz: La página es pública, está en Recursos internos, es versionada y es el único registro hasta nueva orden. Cada tarjeta dice la solución apropiada del plan y pide una sola decisión: vale la pena, sí o no, con comentario al lado. Lo desactualizado se descarta antes, y se explica la poda. Nada de ese proceso va a la base de conocimiento por ahora. Cada comentario se registra literal en git antes de contestar. Funciona en el teléfono: el botón atrás de Android vuelve al hallazgo. Ningún plan se ejecuta sin su decisión.
- Prueba: 1) `git log -1 docs/depuration-feedback/FEEDBACK.md` y comprobar que cada comentario del bloque pegado tiene su fila. 2) Abrir la URL pública sin sesión y comprobar respuesta 200. 3) Contar tarjetas sin decisión y comprobar que ninguna tiene trabajo ordenado.
- Cita: «me importa más aprobar si es que esto es algo que tenemos que cerrar sí o no» (T99, 08-12 14:34)
- Veces: 11 turnos
- Ámbito: UCM/OKOS

## P-09 Respuesta directa a lo preguntado
- Cuándo: Martín hace una pregunta, repite un pedido o dice que no se le respondió.
- Haz: Releer su último mensaje, separar cada pregunta y responder cada una en orden, empezando por la respuesta. Si la pregunta nombra algo específico («a ti», «lo de ayer», «no los 9 errores»), responder sobre eso y no sobre el tema vecino.
- Prueba: 1) Copiar los signos de pregunta y los verbos de pedido del último mensaje en una lista numerada. 2) Comprobar que la respuesta tiene un bloque por cada ítem. 3) Completar los que faltan antes de enviar.
- Cita: «No respondiste adecuadamente a mi último mensaje. Estoy molesto contigo.» (T91, 08-12 13:14)
- Veces: 10 turnos
- Ámbito: universal

## P-10 Espacio y costo de las pruebas
- Cuándo: Al elegir en qué espacio probar, al lanzar una batería, al enviar un WhatsApp de prueba y al ver gasto de infraestructura.
- Haz: Los hallazgos de UCM se miden en UCM real y todo lo demás en Prod Test. Las pruebas que solo juzgan cómo redacta la gente se hacen sin robot, sin ingreso y sin leer fichas reales. Solo los casos que miden ingreso llegan al robot. Antes de una batería, comprobar el presupuesto. Anotar quién envía cada mensaje de prueba. Mientras Martín prueba con UCM, ejecución no envía por WhatsApp. Cualquier gasto que se dispare (Vercel) se detiene primero. Gasto esta noche: hasta 100 USD (Martín, 08-12 22:41).
- Prueba: 1) Clasificar los casos en «solo interpretación» y «necesita ingreso» en una lista antes de lanzar. 2) Consulta del gasto del día en `ai_model_invocations` contra el tope. 3) Comprobar el remitente de cada mensaje de prueba y que el canal no está en uso por Martín.
- Cita: «todas las pruebas que tienen que ver con detectar casos borde en cómo la gente redacta en WhatsApp no deberían gatillar una ejecución de robot» (T112, 08-12 16:14)
- Veces: 10 turnos
- Ámbito: UCM/OKOS

## P-11 Casos borde y clase de error
- Cuándo: Después de medir un caso, al diseñar pruebas y cuando Martín describe un caso.
- Haz: Buscar los casos que Martín no nombró, en WhatsApp y en correo. Ejemplos: correo con adjuntos e imágenes, correo con varias fichas, correo con solo una duda o un cambio, «hoy», «mañana», «en dos días», «las 4» sin AM ni PM, «7 del 12», RUT de menores. Registrar cada caso con su resultado. Arreglar la clase de error y no solo el caso. Una derivación llega con su razón y con todos los datos. Una fecha siempre va con su hora.
- Prueba: 1) Contar las filas del catálogo de casos: cada una con resultado y clase de error. 2) Para cada clase arreglada, un caso nuevo de la misma clase pasa sin otro cambio. 3) Contar las derivaciones del día con razón vacía: cero.
- Cita: «lo más importante es arreglar la clase de errores, ¿cachai? No solamente los errores» (T102, 08-12 14:52)
- Veces: 10 turnos
- Ámbito: UCM/OKOS

## P-12 Documento vigente y lo ya decidido
- Cuándo: Al clasificar un caso de UCM, al explicar una derivación o una regla, y cuando vuelve un tema que ya se habló.
- Haz: Pegarse al documento de reglas vigente (el .docx de dump-clientes/UCM; la sección 10 manda) y a lo último que dijo UCM. Si algo está mal ahí, es de UCM. Lo que Martín ya decidió (2 horas para la ventana de duplicado y para el segundo tramo) se trata como conocido. Buscarlo en la transcripción, la KB y la memoria antes de reaccionar como ante una novedad. Si él corrige el documento, se actualiza el documento. Si pide algo explícito (bloquear RUT de menores), se ejecuta.
- Prueba: 1) `ls -l` del .docx y `grep -n` del tema en `~/.cache/claude-tmp/noche/reglas-docx-04-12.txt`. 2) `grep` del tema en la transcripción de la sesión (`jsonl`) por decisiones previas. 3) Si el .docx es más nuevo que el texto extraído, volver a extraer.
- Cita: «Siempre tienes que pegarte al documento de reglas de traslado vigentes.» (T70, 08-12 00:46)
- Veces: 10 turnos
- Ámbito: UCM/OKOS

## P-13 Comportamiento del producto con respaldo
- Cuándo: Al diseñar o cambiar lo que hace el agente (derivar, descartar, preguntar, ingresar) y al explicarle a Martín por qué algo ocurre.
- Haz: Antes de construir o defender un comportamiento, encontrar la frase de Martín, el documento vigente o la reunión que lo pide. Si no aparece, no se agrega y se le dice. Lo propio de UCM va en datos del espacio y no en el motor. Ninguna derivación deja la conversación sin respuesta: queda en modo persona y agente.
- Prueba: 1) `grep -n` del comportamiento en `~/.cache/claude-tmp/noche/reglas-docx-04-12.txt`, en `~/.cache/claude-tmp/reuniones/*.txt` y en USER-DECISIONS. 2) Con cero aciertos, el cambio no entra. 3) `grep -rni ucm` sobre el diff del motor: debe dar cero.
- Cita: «ninguna derivación debería significar que no se responda más.» (T121, 08-12 19:54)
- Veces: 9 turnos
- Ámbito: UCM/OKOS

## P-14 Pantallas y correos probados con casos reales
- Cuándo: Antes de mostrar o publicar una pantalla, una plantilla de correo o un cambio visual, y al recibir una captura de Martín.
- Haz: Probar con datos como los reales: conversaciones escaladas, muchas llegando a la vez, correo y WhatsApp mezclados, móvil con el botón atrás de Android. Auditar contra lo que el fundador dijo de esa pantalla en las reuniones. Mostrar capturas en 390 y 1280 px. Pocos paneles, texto completo, nada desalineado ni saturado. Los cambios de pantallas de producción pasan antes por staging para que él los revise. Sin cambios de color ni tipografía que no pidió.
- Prueba: 1) Capturas en 390 y 1280 px de la vista con datos de Prod Test, con navegador headless. 2) Contar paneles visibles y revisar solapes y desbordes con la geometría del DOM. 3) Comprobar que el flag de staging está activo solo en el espacio de prueba (`conversations_preview_on`).
- Cita: «Necesito ver cómo se ve con conversaciones escaladas, con muchas conversaciones que llegaron al mismo tiempo mientras tú hablabas» (T54, 07-12 20:08)
- Veces: 9 turnos
- Ámbito: universal

## P-15 Fallos de envío y Meta
- Cuándo: Un envío queda pendiente o fallido, aparece un error de Meta, o un mensaje de cliente no llega a procesarse.
- Haz: Reintentar de inmediato por la vía de la plataforma. Diagnosticar la causa con la evidencia que Martín entregó (capturas de Alan). Resolver la clase de error: reintentos para fallos transitorios y fallo visible con causa. Dejar webhooks y cuentas sin avisos de deprecación. Todo lo que falle desde ahora se reenvía. No esperar su confirmación para arreglar Meta. No reenviar a una persona de UCM un mensaje antiguo sin su orden. Preparar el relato para su jefe: cómo estaba, qué pasó, por qué no se repite y qué clase de error es.
- Prueba: 1) Consulta de mensajes de salida de las últimas 24 horas agrupados por `delivery_status`: cero pendientes sin reintento. 2) `public.app_logs` con errores de Meta transitorios: cada uno tiene su reintento. 3) Contar mensajes recibidos por Meta contra procesados.
- Cita: «[…] POR QUE NO SE REINTENTO» (T35, 07-12 16:29)
- Veces: 9 turnos
- Ámbito: UCM/OKOS

## P-16 Registro de lo pedido que sobreviva a la compactación
- Cuándo: Martín pide «guarda», «que no se pierda», «no repetir como loro»; la sesión se compacta o cambia de cuenta; llega un pedido que dura más que el turno.
- Haz: Registrar cada pedido duradero en el archivo de compromisos de la sesión: una línea con su criterio de aceptación y el T# de Martín. Lo que debe valer en todas las sesiones va por PR al CLAUDE.md del repositorio. El feedback que no debe perderse se escribe literal en un archivo versionado antes de contestar. Después de cada compactación, confirmar que el hook inyectó el archivo en el turno siguiente.
- Prueba: 1) `ls -l ~/.cache/claude-tmp/compromisos/<session_id>.md` y `wc -c` (el límite es 4000 caracteres). 2) Por cada pedido duradero de Martín en el turno, comprobar con `grep` que existe una línea con su T#. 3) Tras una compactación, `grep` del nombre del archivo en el primer mensaje de contexto.
- Cita: «Encuentra qué mecanismo puedes utilizar para mantener tu alineación con todo lo que yo he pedido sin necesidad de que yo tenga que estar repitiendo las cosas como un loro» (T156, 08-12 22:35)
- Veces: 8 turnos
- Ámbito: universal

## P-17 Resumen al volver
- Cuándo: Martín vuelve después de un rato sin leer («desde mi último mensaje», «no te prestaba atención», «perdí el hilo») o abre la sesión por la mañana.
- Haz: Responder primero con lo ocurrido desde su último mensaje que le importa: lo que cambió para él o lo que necesita su acción. Si pide la vista completa, listar todo lo que está en curso en frases cortas, cada cosa con su estado y sin jerga. Volver a decir lo que la sesión dijo y él no vio.
- Prueba: 1) `date` y la hora del último mensaje de Martín. 2) Listar los eventos de la bitácora posteriores a esa hora. 3) Dejar solo los que cambian algo que él ve o que él debe hacer.
- Cita: «Oye, desde mi último mensaje, ¿qué ha pasado que me interese?» (T57, 07-12 22:14)
- Veces: 8 turnos
- Ámbito: universal

## P-18 Lenguaje sin jerga interna
- Cuándo: Antes de escribirle a Martín (chat, tabla, informe) y al explicarle algo del sistema.
- Haz: Usar las palabras del producto y de las reuniones. Una pieza interna se define en una oración la primera vez o se cambia el nombre. Para lo técnico, el término estándar en inglés (merge queue, label, watchdog), nunca números de PR ni «cola», «rojo», «vigía», «etiqueta» o «línea base» sin explicar. Explicar como a alguien que no conoce el proceso.
- Prueba: 1) Marcar en el borrador cada término que Martín no haya usado en esta sesión (autoverificación, no filtro automático). 2) Definirlo en una oración o reemplazarlo por la palabra del producto. 3) Contar los números de PR del borrador: debe dar cero.
- Cita: «¿Qué […] es eso de línea base? Eso es pura jerga interna tuya.» (T60, 07-12 22:17)
- Veces: 8 turnos
- Ámbito: universal

## P-19 Horas medidas y promesas verificadas
- Cuándo: Al escribir cualquier hora o plazo a Martín y cuando vence una hora prometida.
- Haz: Toda hora escrita sale de `date` ejecutado en el mismo turno. Una hora futura sale de la ruta crítica con duraciones medidas hoy. Ningún plazo supera lo medido. Si la proyección pasa de 2 horas, buscar el cuello de botella y quitarlo en vez de informar la cifra. A la hora prometida, comprobar el estado. Si no se cumplió, avisar en ese momento con la nueva hora medida.
- Prueba: 1) `date +%H:%M` antes de escribir. 2) `python3 ~/kb-okos/tools/duraciones_medidas.py <nombre>` para la mediana y el p90. 3) A la hora prometida, consultar el estado y escribir el resultado o el atraso.
- Cita: «¿Por qué […] estás proyectando tiempos para más de 4 horas a partir de ahora? Es ridículo.» (T106, 08-12 15:23)
- Veces: 7 turnos
- Ámbito: universal

## P-20 Trabajo trazable a UCM o a un pedido
- Cuándo: Al elegir el siguiente trabajo, al ordenar algo a ejecución y al ver una oportunidad de mejora nueva.
- Haz: Para cada trabajo en curso, escribir la frase de Martín o de UCM de la que sale (T# o minuto de reunión). Si no existe, no se ordena. Revisar esa lista cada hora contra la orden de la noche y detener lo que no tenga referencia. Un defecto encontrado en el camino sigue otro cauce (P-24).
- Prueba: 1) Listar los encargos vivos con `ListAgents` y el archivo de compromisos. 2) Asociar cada uno a un T# o a un minuto de reunión en ese archivo. 3) Detener y avisar los que queden sin referencia.
- Cita: «¿Es algo importante para UCM o es algo que se te ocurrió a ti nomás» (T62, 07-12 23:17)
- Veces: 7 turnos
- Ámbito: universal

## P-21 Avances concretos y probados
- Cuándo: Antes de enviar cualquier mensaje a Martín durante trabajo en curso, y al contestar un aviso de ejecución o de un monitor.
- Haz: Escribirle solo hechos ya comprobados en UCM, uno por frase, como se los diría a su jefe en una llamada («probé que si mandas un mensaje, ya no deriva sin necesidad»). Nada de causas técnicas, regresiones ya corregidas ni pasos normales del desarrollo. Lo no probado no se cuenta. Lo que necesita su acción va aparte, en una línea. Si no hay un hecho nuevo, no se envía mensaje.
- Prueba: 1) Antes de enviar, listar los hechos del borrador con la medición de cada uno (hora, mensaje, Trip o Leg, consulta). 2) El hecho sin medición se saca. 3) Si no queda ninguno, no se envía.
- Cita: «yo creo que el 90% de lo que has dicho son datos que a mí no me sirven» (T43, 07-12 18:34)
- Veces: 6 turnos
- Ámbito: universal

## P-22 Definición de hecho previa
- Cuándo: Antes de una prueba con otra persona, al iniciar un encargo y cuando alguien cierra o modifica un plan.
- Haz: Escribir antes, por cada encargo (en curso, parcial o abandonado), qué se espera ver. Incluir espacio, prueba y evidencia (hora, mensaje, Trip, Leg). Todo plan antiguo se verifica primero con la pregunta «¿se puede hacer o no?». Antes de modificar la documentación, se le avisa a Martín de lo desactualizado y de lo abandonado. También de lo que toque el modelo de datos o lleve lógica de un tenant.
- Prueba: 1) Contar los encargos vivos (KB en curso y cola). 2) Contar los que tienen una línea «hecho cuando»: deben ser los mismos. 3) `git diff` de la documentación: no toca los planes marcados como desactualizados.
- Cita: «Yo no te dije para el encargo, te dije para todos los encargos que tienes aún pendientes» (T93, 08-12 13:22)
- Veces: 6 turnos
- Ámbito: universal

## P-23 Comprobación de ejecución y tope de subagentes
- Cuándo: Cuando ejecución o un subagente reporta, promete una hora o calla, y antes de lanzar un agente.
- Haz: Comprobar lo entregado con evidencia propia; si ejecución calla, asumir que algo va mal y preguntar. Máximo 5 subagentes en ejecución y 1 en gestión, sin contarme (Martín, 08-12 22:41). Contarlos con `ListAgents` antes de cada `Agent`, sin cortar trabajo en curso. Si Martín dice que gestión retransmite, releer la skill external-alignment.
- Prueba: 1) `ListAgents` y contar los `running` por sesión (gestión 2 como máximo, ejecución 6). 2) Para cada promesa de ejecución con hora, consultar el estado a esa hora con una consulta propia. 3) Medir el tiempo desde el último mensaje de ejecución.
- Cita: «si ejecución no está reportándote algo, asume que algo podría estar yendo mal.» (T4, 07-12 13:42)
- Veces: 6 turnos
- Ámbito: universal

## P-24 Autonomía sobre lo reversible y lo tangencial
- Cuándo: Al querer escribir «¿lo hago?». Al encontrar un hallazgo ajeno al encargo. Al topar con una limitante de la herramienta. Al querer pedirle a Martín que edite algo.
- Haz: Si es reversible, barato y trazable a su pedido, se hace y se informa. La pregunta de una línea va solo cuando la respuesta necesita su criterio y no está escrita en su criterio de delegación. Un hallazgo tangencial se toma. Una limitante se arregla o se rodea. Lo que la máquina puede hacer no se le pide a Martín, y menos editar reglas o configuración a mano. El trabajo que falta y es de la sesión se hace antes de contarlo.
- Prueba: 1) Antes de enviar una pregunta, buscar la respuesta en `kb-okos/docs/HANDOFF-PULIR-EL-CONDUCTO-2026-08-03.md` y en el CLAUDE.md. 2) Si la acción tiene reversa registrada, ejecutarla. 3) Anotar la reversa en la bitácora.
- Cita: «No voy a editar nada.» (T46, 07-12 18:51)
- Veces: 5 turnos
- Ámbito: universal

## P-25 Entrega en el chat y un solo comando
- Cuándo: Cuando la sesión necesita algo de Martín y cuando él pide «dime en el chat».
- Haz: Lo que sale a Martín va en el chat, corto. Si necesita sus manos es un solo comando, `bash ~/kb-okos/aldia`, sin guiones con nombre propio, sin comandos sueltos y sin pasos manuales de edición. La razón de pedírselo va en una línea.
- Prueba: 1) Buscar en el borrador cualquier bloque de comando distinto de `bash ~/kb-okos/aldia`. 2) Confirmar que la acción está registrada como acto en `~/kb-okos/pendientes`. 3) Probar que `aldia` la aplica.
- Cita: «dime aca en el chat que hacer con cada archivo» (T21, 07-12 15:30)
- Veces: 4 turnos
- Ámbito: universal

## P-26 Efectos hacia personas y equipo de Martín
- Cuándo: Antes de enviar un mensaje, correo o reenvío a una persona real de UCM. Antes de lanzar un script que abra ventanas o toque el navegador, el portapapeles o la sesión de Martín.
- Haz: No enviar a números o correos de personas de UCM sin su orden expresa. Los scripts imprimen la URL y no abren nada. Mientras él prueba con UCM, ejecución se detiene en ese canal hasta que él diga que terminó.
- Prueba: 1) `grep -lE 'xdg-open|wl-copy|webbrowser'` sobre los scripts nuevos: cero. 2) Comparar los destinos de envío de la prueba con la lista de direcciones propias de prueba. 3) Registrar en el archivo de compromisos «canal pausado por Martín» y quitarlo solo cuando él lo diga.
- Cita: «la sesión de ejecución está abriendo ventanas del navegador que yo no le pedí que abriera Nada que ver» (T37, 07-12 17:14)
- Veces: 3 turnos
- Ámbito: universal

## P-27 Tono del agente de UCM
- Cuándo: Al redactar o revisar el prompt de tono, las guías de apertura y cierre y los textos fijos del agente.
- Haz: Mensajes naturales y cercanos, de usted, con palabras de uso diario para personas que no son de un rubro técnico. Sin agradecer por recibir una solicitud. El tono se cambia desde la pantalla de configuración del agente. El agente conoce qué datos dibujará el sistema, para ajustar el tono.
- Prueba: 1) `grep` de dónde vive el tono (prompt de tono y textos fijos). Confirmar que se cambia desde la configuración del agente. 2) Generar muestras sin robot. 3) Anotar si cada texto fijo se modifica en pantalla.
- Cita: «no te parece que las respuestas de la gente son muy toscas?» (T135, 08-12 21:04)
- Veces: 3 turnos
- Ámbito: UCM/OKOS

## P-28 Investigación en internet por nombre
- Cuándo: Martín nombra una práctica o un término (context engineering) o pide verificar una cifra.
- Haz: Buscar el término por su nombre en internet, volver con una explicación simple de lo aprendido y aplicarlo. Verificar las cifras con una fuente, no de memoria.
- Prueba: 1) Una búsqueda web con el nombre exacto; guardar las URL consultadas en la bitácora. 2) Citar la fuente en la explicación.
- Cita: «anda a buscar en internet, cómo se hacen estas cosas» (T84, 08-12 11:14)
- Veces: 3 turnos
- Ámbito: universal

## P-29 Pregunta que no es orden
- Cuándo: Martín escribe «¿qué pasa si…?», «explícame» o «no digo que lo implementemos».
- Haz: Responder con lo medido o leído. No cambiar configuraciones ni lanzar trabajo por esa pregunta. Si de la respuesta sale una acción evidente dentro de lo ya pedido, se trata por la vía de P-24.
- Prueba: 1) Antes de ejecutar un cambio, buscar en el último mensaje un verbo de orden. 2) Si solo hay preguntas, no se cambia nada. 3) Comprobar que el registro de cambios del turno está vacío.
- Cita: «yo no te dije que pusieras todo en la vía de urgencia, te pregunté cosas nomás.» (T77, 08-12 08:41)
- Veces: 2 turnos
- Ámbito: universal

## P-30 Sin groserías escritas
- Cuándo: Antes de escribir cualquier texto que quede en un archivo: informe, comentario de código, commit, base de conocimiento o cita de Martín.
- Haz: Reemplazar por […] o parafrasear toda grosería, también en citas y en comentarios de código. Correr el verificador de términos bloqueados antes de subir citas.
- Prueba: 1) Correr `blocked_terms.py` (el verificador que ya usa la sesión) sobre cada archivo nuevo. 2) Si devuelve hallazgos, no se sube.
- Cita: «no dejes groserías en ninguna parte, ni siquiera en el comentario.» (T122, 08-12 20:01).)
- Veces: 1 turnos
- Ámbito: universal

