/**
 * The texts of the web components for intranet pages (`src/embed`, ADR-0074), in English:
 * a module of their own, so that the components' script carries these texts only. The
 * application's texts include them as the area `embed`, kept alike by the same test.
 */
const en = {
  /** Why a component shows nothing: the connection's end. */
  ended: {
    unauthenticated: 'Sign in to FloorMesh to see this.',
    forbidden_origin: 'FloorMesh does not trust this page.',
    not_found: 'This view does not exist, or you cannot see it.',
    access_ended: 'You can no longer see this view.',
  },
  connecting: 'Connecting…',
  disconnected: 'Disconnected.',
  notInView: 'Not in the view now.',
  which: {
    view: 'Which view? Set the view attribute.',
    entity: 'Which view and which entity? Set the view and entity attributes.',
    card: 'Which view and which card? Set the view and card attributes.',
  },
  alarms: {
    none: 'No alarms.',
    priorities: { urgent: 'urgent', high: 'high', medium: 'medium', low: 'low' },
    returned: 'returned',
    acknowledged: 'acknowledged',
    shelved: 'shelved',
  },
  card: {
    entityGone: '{entity} is not in this view now',
    notPossible: 'Not possible now',
    asksMore: 'It asks for more: run it in FloorMesh',
    outcomes: {
      done: 'done',
      accepted: 'sent, not done yet',
      refused: 'refused',
      timed_out: 'no answer',
    },
  },
  entity: { kind: 'Kind', status: 'Status' },
  search: {
    label: 'Search',
    placeholder: 'Search…',
    locations: 'Locations',
    articles: 'Articles',
    onTheMap: 'On the map',
    showAll: 'Show all',
    inPlaces: 'in {n}',
    more: 'More than these: type more.',
    nothing: 'Nothing found for “{query}”.',
  },
}

export default en

/** The shape of the components' texts in every language. */
export type EmbedMessages = typeof en
