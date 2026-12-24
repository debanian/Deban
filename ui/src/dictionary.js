// The IPADIC dictionary ships with the app and is loaded only when a sentence
// with furigana is first shown. Nothing is fetched from another host.
import base from '../node_modules/@patdx/kuromoji/dict/base.dat.gz?url&no-inline'
import cc from '../node_modules/@patdx/kuromoji/dict/cc.dat.gz?url&no-inline'
import check from '../node_modules/@patdx/kuromoji/dict/check.dat.gz?url&no-inline'
import tid from '../node_modules/@patdx/kuromoji/dict/tid.dat.gz?url&no-inline'
import tidMap from '../node_modules/@patdx/kuromoji/dict/tid_map.dat.gz?url&no-inline'
import tidPos from '../node_modules/@patdx/kuromoji/dict/tid_pos.dat.gz?url&no-inline'
import unk from '../node_modules/@patdx/kuromoji/dict/unk.dat.gz?url&no-inline'
import unkChar from '../node_modules/@patdx/kuromoji/dict/unk_char.dat.gz?url&no-inline'
import unkCompat from '../node_modules/@patdx/kuromoji/dict/unk_compat.dat.gz?url&no-inline'
import unkInvoke from '../node_modules/@patdx/kuromoji/dict/unk_invoke.dat.gz?url&no-inline'
import unkMap from '../node_modules/@patdx/kuromoji/dict/unk_map.dat.gz?url&no-inline'
import unkPos from '../node_modules/@patdx/kuromoji/dict/unk_pos.dat.gz?url&no-inline'

const FILES = {
  'base.dat.gz': base, 'cc.dat.gz': cc, 'check.dat.gz': check, 'tid.dat.gz': tid,
  'tid_map.dat.gz': tidMap, 'tid_pos.dat.gz': tidPos, 'unk.dat.gz': unk, 'unk_char.dat.gz': unkChar,
  'unk_compat.dat.gz': unkCompat, 'unk_invoke.dat.gz': unkInvoke, 'unk_map.dat.gz': unkMap,
  'unk_pos.dat.gz': unkPos,
}

async function loadArrayBuffer(name) {
  const response = await fetch(FILES[name])
  if (!response.ok) throw new Error(`dictionary ${name}: ${response.status}`)
  const bytes = new Uint8Array(await response.arrayBuffer())
  // Some servers already decompress .gz files; the magic number tells.
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return bytes.buffer
  return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer()
}

let building = null

export function tokenizer() {
  building ??= import('@patdx/kuromoji')
    .then(({ TokenizerBuilder }) => new TokenizerBuilder({ loader: { loadArrayBuffer } }).build())
    .catch((error) => { building = null; throw error })
  return building
}
