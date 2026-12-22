// The states tools/map-check.sh puts the network map in, each by its name. Add one here to have it checked; the rules
// are in rules.js. The nodes are the hub demo's own (docs/development.md) and others from its made-up 1950 to 1999, with
// N0X.. app users.
//
// A state says who is on which hub, and nothing else is on the map:
//   hubs:    { hub: { cards, nodes, apps, dialed } }, each a list of ids: repeaters and bridges, stations in Linked nodes,
//            app users, and nodes the hub dialed out to. A repeater or bridge in no hub goes to "Not on a hub".
//   talk:    who talks. Where their audio goes is worked out as the server does (message.js).
//   links:   { node: how } for a link that isn't an ordinary one: "listens" (the node only listens), "heard" (the hub
//            only listens to it) or "connecting".
//   joins:   [upper hub, lower hub, how] for two joined hubs; how is "" or "connecting", or "listens" (the lower one only
//            listens).
//   hide:    the filters switched off: "nodes", "apps".
//   scroll:  "hub:kind" of a crowded box, checked all the way down as it scrolls.
//   open:    { node: far nodes } for open +N branches.
//   wraps:   "hub:kind" of a box that has to have more than one row in the wide form, or the state shows nothing.
//
// What a state names has to be on the page, or it fails: one that can't be set up never passes.

const BRIDGE = "1988";
const CARDS = ["1990", "1991", "1992", BRIDGE];
const SEVEN = ["1981", "1957", "1958", "1959", "1974", "1982", "1985"];
const crowdOf = (count) => Array.from({ length: count }, (_, index) => `N0X${"ABCDEFGHIJKLMNOPQRSTUVWXYZ"[index % 26]}${"ABC"[Math.floor(index / 26)]}`);

const HUB = { cards: CARDS, nodes: ["1981", "1957", "1958"], apps: ["N0APP", "N0XAA"] };
const BUSY = { hubs: { 1993: HUB }, links: { 1958: "listens" } };
const WRAPPED = { hubs: { 1993: { ...HUB, nodes: SEVEN } }, wraps: "1993:nodes" };
const CROWD = { hubs: { 1993: { ...HUB, apps: crowdOf(60) } }, scroll: "1993:apps" };
const DIALED = { hubs: { 1993: { ...HUB, dialed: ["1983"] } } };

const VALLEY = { cards: ["1996"], nodes: ["1985"] };
const EVENT = { cards: ["1990"], nodes: ["1983"] };
const JOINED = { hubs: { 1993: HUB, 1997: VALLEY }, joins: [["1993", "1997"]] };
const THREE = { 1993: { ...HUB, cards: ["1991", "1992", BRIDGE] }, 1994: EVENT, 1997: VALLEY };
const CHAIN = { hubs: THREE, joins: [["1993", "1997"], ["1997", "1994"]] };
const STAR = { hubs: THREE, joins: [["1993", "1994"], ["1993", "1997"]] };

const FOUR = {
  hubs: { 1993: { ...HUB, cards: ["1992", BRIDGE] }, 1994: EVENT, 1995: { cards: ["1991"], nodes: ["1987"] }, 1997: VALLEY },
  joins: [["1993", "1994"], ["1993", "1995"], ["1993", "1997"], ["1994", "1995"], ["1994", "1997"]],
};

const only = (group) => ({ hubs: { 1993: group } });

const STATES = {
  rest: BUSY,

  // One talker, with everyone else listening, and with nobody else on the hub.
  repeater: { ...BUSY, talk: ["1991"] },
  "repeater-alone": { ...only({ cards: ["1991"] }), talk: ["1991"] },
  bridge: { ...BUSY, talk: [BRIDGE] },
  "bridge-alone": { ...only({ cards: [BRIDGE] }), talk: [BRIDGE] },
  linked: { ...BUSY, talk: ["1981"] },
  "linked-alone": { ...only({ nodes: ["1981"] }), talk: ["1981"] },
  app: { ...BUSY, talk: ["N0APP"] },
  "app-alone": { ...only({ apps: ["N0APP"] }), talk: ["N0APP"] },
  // Alone in their box, so it has no listeners' line, but others on the hub listen.
  "linked-alone-in-box": { ...only({ ...HUB, nodes: ["1981"] }), talk: ["1981"] },

  // Two talkers: in one box, in two, on both sides of the hub, both repeaters, and nobody left in a box to listen.
  "two-in-box": { ...BUSY, talk: ["1981", "1957"] },
  "two-boxes": { ...BUSY, talk: ["1981", "N0APP"] },
  "two-sides": { ...BUSY, talk: ["1991", "1981"] },
  "two-repeaters": { ...BUSY, talk: ["1990", "1992"] },
  "two-all-of-box": { ...only({ ...HUB, nodes: ["1981", "1957"] }), talk: ["1981", "1957"] },

  // Links that aren't ordinary ones.
  "listen-only": { ...BUSY, links: { 1958: "listens", 1990: "listens", 1992: "heard" } },
  "listen-only-talk": { ...BUSY, links: { 1958: "listens", 1990: "listens", 1992: "heard" }, talk: ["1981"] },
  "heard-talks": { ...BUSY, links: { 1992: "heard" }, talk: ["1992"] },
  connecting: { ...BUSY, links: { 1957: "connecting", 1990: "connecting" }, talk: ["1981"] },
  // Heard on one hub, and a listener by its link to another: no listeners' line there while it talks.
  "on-two-hubs": { hubs: { 1993: HUB, 1997: { ...VALLEY, nodes: ["1985", "1981"] } }, joins: [["1993", "1997"]], links: { "1997 1981": "listens" }, talk: ["1981"] },

  "dialed-rest": DIALED,
  dialed: { ...DIALED, talk: ["1981"] },
  "dialed-talks": { ...DIALED, talk: ["1983"] },
  "dialed-two": { ...only({ ...HUB, dialed: ["1983", "1987"] }), talk: ["1987"] },

  "wrapped-rest": WRAPPED,
  wrapped: { ...WRAPPED, talk: ["1981"] },
  "wrapped-two": { ...WRAPPED, talk: ["1981", "1974"] },
  "wrapped-repeater": { ...WRAPPED, talk: ["1990"] },

  "crowd-rest": CROWD,
  crowd: { ...CROWD, talk: ["1981"] },
  "crowd-talks": { ...CROWD, talk: ["N0XGA"] },
  "crowd-two": { ...CROWD, talk: ["N0XGA", "N0XHA"] },

  "joined-rest": JOINED,
  "joined-down": { ...JOINED, talk: ["1981"] },
  "joined-up": { ...JOINED, talk: ["1996"] },
  "joined-both": { ...JOINED, talk: ["1981", "1996"] },
  "joined-connecting": { ...JOINED, joins: [["1993", "1997", "connecting"]], talk: ["1981"] },
  "joined-listens": { ...JOINED, joins: [["1993", "1997", "listens"]], talk: ["1981"] },
  "joined-listens-rest": { ...JOINED, joins: [["1993", "1997", "listens"]] },
  "chain-rest": CHAIN,
  "chain-first": { ...CHAIN, talk: ["1981"] },
  "chain-middle": { ...CHAIN, talk: ["1996"] },
  "chain-last": { ...CHAIN, talk: ["1990"] },
  // Both joined to the first, so the join to the last goes round the one between.
  "star-rest": STAR,
  star: { ...STAR, talk: ["1981"] },
  "star-last": { ...STAR, talk: ["1996"] },
  "four-hubs": FOUR,

  "hidden-rest": { ...BUSY, hide: ["nodes", "apps"] },
  hidden: { ...BUSY, hide: ["nodes"], talk: ["1991"] },
  "hidden-talks": { ...BUSY, hide: ["nodes"], talk: ["1981"] }, // a talker shows all the same

  "branch-rest": { ...BUSY, open: { 1957: ["1950", "1951"] } },
  branch: { ...BUSY, open: { 1957: ["1950", "1951"] }, talk: ["1981"] },
  "branch-talks": { ...BUSY, open: { 1981: ["1950", "1951"] }, talk: ["1981"] },
  "branches-three": { ...BUSY, open: { 1957: ["1950"], 1958: ["1951"], 1981: ["1952"] } },
};

// What is known to break a rule and isn't to be fixed now: printed as known, with the reason, and no failure. An entry is
// for one rule in one state, at `widths` from the first to the last, on just these `lines` (in the order of their names),
// and only as bad as it is known to be: `says` is what the rule says of them, and the number in it is at least `least`.
// Anything else is a failure. Take an entry out once the drawing is fixed.
const KNOWN = [
  { state: "four-hubs", rule: "crossing", lines: "join 1993-1995 / join 1994-1997", says: /^cross$/, widths: [320, 1980], why: "with four hubs and five joins two brackets cross, as they did before arakasi1/sm-elite#286" },
  { state: "four-hubs", rule: "gap", lines: "join 1993-1997 / join 1994-1997", says: /^([\d.]+) px apart, under 12$/, least: 7.3, widths: [980, 1980], why: "with four hubs and five joins two brackets turn in one 22 px gap between bands" },
  { state: "four-hubs", rule: "gap", lines: "join 1993-1997", says: /^([\d.]+) px from 1996, under 8$/, least: 7.3, widths: [980, 1980], why: "the same two brackets, one of them beside the card under that gap" },
  { state: "branches-three", rule: "gap", lines: "branch 1993|1958", says: /^([\d.]+) px from 1981, under 8$/, least: 5.3, widths: [1798, 1980], why: "the lines of several open branches in one row share the room over it" },
  { state: "branches-three", rule: "gap", lines: "branch 1993|1957", says: /^([\d.]+) px from the map's edge, under 4$/, least: 3.8, widths: [1250, 1330], why: "the lines of several open branches share the room beside their boxes" },
];
