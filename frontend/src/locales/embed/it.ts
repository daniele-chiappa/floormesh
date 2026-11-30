import type { EmbedMessages } from './en'

/** The texts of the web components for intranet pages, in Italian. */
const it: EmbedMessages = {
  ended: {
    unauthenticated: 'Accedi a FloorMesh per vederlo.',
    forbidden_origin: 'FloorMesh non si fida di questa pagina.',
    not_found: 'Questa vista non esiste, o non puoi vederla.',
    access_ended: 'Non puoi più vedere questa vista.',
  },
  connecting: 'Connessione…',
  disconnected: 'Disconnesso.',
  notInView: 'Ora non è nella vista.',
  which: {
    view: "Quale vista? Scrivila nell'attributo view.",
    entity: 'Quale vista e quale entità? Scrivile negli attributi view ed entity.',
    card: 'Quale vista e quale scheda? Scrivile negli attributi view e card.',
  },
  alarms: {
    none: 'Nessun allarme.',
    priorities: { urgent: 'urgente', high: 'alta', medium: 'media', low: 'bassa' },
    returned: 'rientrato',
    acknowledged: 'preso in carico',
    shelved: 'sospeso',
  },
  card: {
    entityGone: '{entity} ora non è in questa vista',
    notPossible: 'Ora non si può',
    asksMore: 'Chiede altro: eseguila in FloorMesh',
    outcomes: {
      done: 'fatto',
      accepted: 'mandato, non ancora fatto',
      refused: 'rifiutato',
      timed_out: 'nessuna risposta',
    },
  },
  entity: { kind: 'Tipo', status: 'Stato' },
  search: {
    label: 'Cerca',
    placeholder: 'Cerca…',
    locations: 'Ubicazioni',
    articles: 'Articoli',
    onTheMap: 'Sulla mappa',
    showAll: 'Mostra tutti',
    inPlaces: 'in {n}',
    more: 'Ce ne sono altri: scrivi di più.',
    nothing: 'Niente per «{query}».',
  },
}

export default it
