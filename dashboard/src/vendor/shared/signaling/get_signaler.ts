// Adapted for the Stretch 4 Security Robot dashboard. See licenses/ and README.md.
// The dashboard uses only the upstream LAN signaling protocol.
import { LocalSignaling } from './LocalSignaling';
export function createSignaler(props) { return new LocalSignaling(props); }

