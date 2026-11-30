# Glossary

The words the interface uses for its things, in English and in Italian
([languages](i18n.md)). A translation keeps to them, so that a thing has one name
everywhere; a new word comes here first.

| English | Italiano | What it is |
| --- | --- | --- |
| map | mappa | A site's plan, floor by floor; views show it live ([maps](maps.md)) |
| floor | piano | One level of a map, at an elevation |
| ground floor | piano terra | A new map's first floor |
| elevation | quota | A floor's height above the site's level, in metres |
| storey height | altezza di piano | Where walls drawn up to the floor above reach |
| draft | bozza | The map's next version, edited; viewers see nothing of it until it is published |
| publish | pubblicare | Make the draft the version views show |
| version | versione | A published state of a map, kept |
| view | vista | What a group of people sees live: maps, layers, entities ([views](views.md)) |
| live | dal vivo | What a view shows now, as it happens |
| replay | rivedere | Playing a view's past again, on the same map |
| window | finestra | What a click on an entity opens: on the map, or kept in a window |
| card | scheda | A box of information placed on the map ([cards](cards.md)) |
| heatmap | mappa di calore | Where time was spent, a signal was weak, energy was used, coloured on the floor |
| share link | link di condivisione | A link that opens a public view without signing in |
| layout | disposizione | Where a view's windows sit; a view may have a default one |
| roll call | appello | Who is inside during an evacuation, and who is missing |
| drawing | disegno | An uploaded DXF, DWG or SVG file, read only |
| import | importare, import | Reading a drawing into the draft: where it stands, what to keep |
| crop | ritaglio | The part of a drawing kept |
| sketch | sketch | What is drawn in the editor on a floor, over the drawings ([editor](editor.md)) |
| layer | layer | A group of shapes or of a drawing's elements, shown or hidden together |
| tool | strumento | What a click on the map does: select, wall, door or window… |
| draw as | disegna come | The kind of shape a tool draws: a zone of a type, racks, a floor… |
| wall | muro | A line with a thickness, a side and a height |
| building | edificio | Walls closed round, with its floor and its number |
| room | locale | A space a building's walls close, numbered `1.01`, `1.02`… |
| zone | zona | An area of a use: danger, picking, charging, walkway… |
| floor (area) | pavimento | The ground drawn under everything on a floor |
| door or window | porta o finestra | An opening placed on a wall |
| stairs, ramp | scale, rampa | What joins two floors, drawn by their walking line |
| elevator | ascensore | A shaft and its car between floors |
| rack | scaffale | Storage racks, with bays and levels |
| location | ubicazione | A storage location, with the warehouse system's code |
| object | oggetto | A widget placed on the map |
| widget | widget | How a kind of thing looks and what it does ([widgets](widgets.md)) |
| build | costruire, costruzione | Turning the draft's sources into the scenes views show |
| check | controllo | What the draft would break if published: errors and warnings |
| warning | avviso | A problem the draft can be published with |
| manifest | manifest | A map's sources and settings as YAML, under *Advanced* |
| layer rules | regole dei layer | What a drawing's layers become: walls, racks, zones |
| entity | entità | A thing that moves or has a state: an AGV, a person, a sensor |
| event | evento | Something an entity did or that happened to it: entered a zone, raised an alarm |
| acknowledge (an alarm) | prendere in carico | Say someone is dealing with an alarm |
| shelve (an alarm) | sospendere | Silence an alarm for a while, still recorded |
| assignment | assegnazione | A person given to an entity or a place, for a shift or a time |
| unshelve (an alarm) | togliere la sospensione | Bring a shelved alarm back before its time |
| journal (of an alarm) | registro | What happened to an alarm, and who did it |
| evacuation | evacuazione | Every siren sounds and everyone goes to the muster point |
| stop (of a machine) | fermo | A time a machine did not produce; it may have a reason |
| reason (of a stop) | causa | Why a machine stopped: a fault, material, tooling… |
| availability, performance, quality | disponibilità, prestazioni, qualità | The three factors of OEE ([OEE](oee.md)) |
| loss | perdita | Time or pieces OEE does not count as good production |
| meter | contatore | A device that measures energy, gas, water or air |
| baseline | linea di base | What a site would use without the savings, from a model ([energy](energy.md)) |
| proposal | proposta | An action the agent proposes in a view, carried out on the person's yes |
| connector | connettore | Where entities come from, and where events go ([connectors](connectors.md)) |
| integration | integrazione | Another system's HTTP endpoint FloorMesh calls: for a widget's action, a card, a probe ([integrations](integrations.md)) |
| probe | sonda | An integration the server calls when something happens to an entity ([widgets](widgets.md#probes)) |
| endpoint | endpoint | Where another system answers: an HTTP address, an OPC UA server's `opc.tcp://…` |
| device | dispositivo | A machine, a sensor or a PLC a connector reads |
| certificate | certificato | What an OPC UA server and FloorMesh show each other before they talk |
| trusted (a certificate) | attendibile | Accepted, after its thumbprint is checked: the connection goes ahead |
| thumbprint | impronta digitale | A certificate's SHA-1 or SHA-256 digest, to check against the one the server shows |
| node (OPC UA) | nodo | A thing in an OPC UA server: a folder, an object, a variable |
| browse | esplorare | List an OPC UA server's nodes, folder by folder |
| connector type | tipo di connettore | What a connector speaks and its config's fields: `mqtt-generic`, `opcua`, `simulator`… |
| inbound, outbound (a connector) | in entrata, in uscita | Brings entities in, or sends events out |
| broker | broker | The MQTT server devices publish to and connectors subscribe to |
| topic | topic | Where an MQTT message is published: `site/A1/tags/7` |
| subscription | iscrizione | A topic pattern an MQTT connector listens to, and what its messages become |
| mapping | mappatura | Which part of a message becomes which field of an entity |
| payload | contenuto | What a message carries, as JSON or text |
| route (of a push) | rotta | A path a `webhook-in` connector takes pushes on, and what they become |
| source | sorgente | Where a value comes from, or the system changes come from |
| agent | agente | The assistant that drafts a map or answers about a view ([agent](agent.md)) |
| place | luogo | A zone with a level (site, building, department, work centre) |
| kind (of entity) | tipo | What an entity is, as its widget draws it: an AGV, a forklift, a person |
| who sees it | chi la vede | A view's or a map's visibility: those given access, everyone signed in, anyone with a link |
| team | team | People given the same access to maps and views ([who sees a view](views.md#who-sees-a-view)) |
| member (of a team) | membro | A person in a team; a person may be in several |
| access: read, write, admin | accesso: lettura, modifica, gestione | What a team may do with a map or a view: see it, change it, and also say who sees it |
| service account | account di servizio | Who an API token acts as: an access of its own, no person behind it |
| show it on the map | mostra sulla mappa | Take the map to an entity, on its floor |
| follow (an entity) | seguire | Keep the map on an entity as it moves, from floor to floor |
| silence (an alarm's sirens) | silenziare | Stop the sirens an alarm sounds; the alarm stays |
| notification (of an alarm) | notifica | An alarm told elsewhere: over MQTT, to a webhook, by e-mail, in the browser |
| trial (of a mapping) | prova | What a message or a push would become, before saving: nothing is saved or sent |
| secret | segreto | A password or a key, given as where the server reads it (`env:NAME`, `file:/run/secrets/name`), never itself |
| people: do not show them, without names, only how many, with names | persone: non mostrarle, senza nome, solo quante sono, con il nome | How a view shows people ([views](views.md#people-and-privacy)) |
| pattern (of layers) | nome con * | Names with `*` for any text, as `zone:*`, under *Advanced* |
| condition | condizione | What a view's entities must meet, written on their fields |
| plinth | zoccolo | How high walls stay where a view in 3D cuts them down |
| template | modello | The HTML of an entity's window, label or card, written with Mustache ([widgets](widgets.md)) |
| 3D model | modello 3D | A `.glb` file, or a shape made from parameters, that draws a widget in 3D |
| tooltip | etichetta | What shows by an entity while the pointer is on it |
| badge (of a widget) | contrassegno | A small SVG drawn over a widget's icon |
| state (of a widget) | stato | A look a widget takes while its condition holds |
| part | parte | A piece of an icon or a 3D model that states and events recolour |
| trail | scia | The path an entity leaves behind it on the map |
| attribute | attributo | A value an entity carries besides its position and status: battery, load |
| system widget | widget di sistema | A widget that comes with FloorMesh: replaced or cloned, not changed |
| simulator | simulatore | An entity made up in the widget studio, to try its states, events and windows |
| link (a widget's type) | collegamento | A widget that draws a line between entities: a cable, a WiFi association |
| cable | cavo | A link laid between two devices' ports, along walls or trays |
| port | porta | Where a cable plugs into a device: a switch's `p1` |
| tray | passerella | What carries cables overhead, drawn as a line |
| opening | porta o finestra | A door, a gate or a window cut in a wall |
| who takes it | chi ci passa | Which kinds of journey may use a flight, a ramp or a lift |
| generator | generatore | What turns a layer's shapes into walls, racks, zones… ([layer rules](maps.md)) |
| person | persona | Someone who works here, as the personnel system says ([people](people.md)) |
| registry of people | anagrafica delle persone | The people, with their badges and departments, for those who may manage it |
| department | reparto | Where a person works, as the personnel system says |
| badge (of a person) | badge | What a person carries; a person on the maps is tracked by it |
| external id | id esterno | A person's id in the personnel system; a CSV import finds people by it |
| active, inactive (a person) | attivo, non attivo | Works here now, or kept in the registry without working here |
| tracked (a person) | tracciata | A person on the maps carries their badge |
| asset (AAS) | asset | A machine or a device, described by its shell ([AAS](aas.md)) |
| shell (AAS) | shell | An Asset Administration Shell: an asset's nameplate, technical data and documents |
| submodel | sottomodello | A part of a shell: its nameplate, its technical data, its documents |
| AASX package | pacchetto AASX | The file a machine's maker gives its shell in, imported on the Assets page |
| alarm rule | regola d'allarme | What raises alarms about entities, places or events, written as YAML ([alarms](alarms.md)) |
| priority (of an alarm) | priorità | How urgent an alarm is: urgent, high, medium, low (urgente, alta, media, bassa) |
| in service, out of service (a rule) | in servizio, fuori servizio | Whether a rule raises alarms now |
| API token | token API | What a machine sends to act as a service account of its own ([API tokens](api-tokens.md)) |
| revoke (a token) | revocare | End a token for good: whatever uses it stops working |
| expires, expired (a token) | scade, scaduto | Past its date, a token no longer works |
| system | sistema | The instance's page for its administrators: version, parts, capacity, warnings and errors |
| health | stato di salute | Whether each part the server needs works |
| part (of the server) | componente | Something the server needs to work: its database, its broker… |
| capacity | capacità | What the server can carry on its machine, measured at start |
| live window | finestra dal vivo | A browser window showing a view live |
| event loop | ciclo degli eventi | Where the server does its work in turn; late, everything waits |
| help | aiuto | The «?» beside a section, and the menu's entry to the guides |
| guide | guida | One of FloorMesh's documents, served by the instance (`/help`) |
| decision (record) | decisione | Why FloorMesh is made as it is: an ADR of `docs/adr/` |
