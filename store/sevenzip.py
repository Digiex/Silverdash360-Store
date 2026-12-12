"""Reads a 7-Zip archive with the standard library only, for the store's package checks: its file names, sizes, and
the first bytes of one file, after decoding every stream and checking every CRC.

Only the coders Python's lzma, bz2 and zlib modules decode are taken: Copy, LZMA, LZMA2, Delta, the branch filters
(x86, PowerPC, IA-64, ARM, ARM Thumb, SPARC), BZip2 and Deflate; so does SharpCompress, the 7z reader Silverdash is to use. An archive using anything else (BCJ2, PPMd, encryption) is refused, as the store couldn't check what's inside."""
import bz2
import lzma
import struct
import zlib

MAGIC = b'7z\xbc\xaf\x27\x1c'
MAX_HEADER = 16 << 20
CHUNK = 1 << 20

K_END, K_HEADER, K_ARCHIVE_PROPERTIES, K_ADDITIONAL_STREAMS, K_MAIN_STREAMS, K_FILES = 0, 1, 2, 3, 4, 5
K_PACK_INFO, K_UNPACK_INFO, K_SUBSTREAMS, K_SIZE, K_CRC, K_FOLDER, K_CODERS_UNPACK_SIZE = 6, 7, 8, 9, 10, 11, 12
K_NUM_UNPACK_STREAM, K_EMPTY_STREAM, K_EMPTY_FILE, K_NAME, K_ENCODED_HEADER, K_DUMMY = 13, 14, 15, 17, 23, 25

FILTERS = {
    b'\x21': lzma.FILTER_LZMA2,
    b'\x03\x01\x01': lzma.FILTER_LZMA1,
    b'\x03': lzma.FILTER_DELTA,
    b'\x03\x03\x01\x03': lzma.FILTER_X86,
    b'\x03\x03\x02\x05': lzma.FILTER_POWERPC,
    b'\x03\x03\x04\x01': lzma.FILTER_IA64,
    b'\x03\x03\x05\x01': lzma.FILTER_ARM,
    b'\x03\x03\x07\x01': lzma.FILTER_ARMTHUMB,
    b'\x03\x03\x08\x05': lzma.FILTER_SPARC,
}
NAMED = {b'\x03\x03\x01\x1b': 'BCJ2', b'\x03\x04\x01': 'PPMd', b'\x06\xf1\x07\x01': 'encryption',
         b'\x04\x01\x09': 'Deflate64'}
COPY, BZIP2, DEFLATE = b'\x00', b'\x04\x02\x02', b'\x04\x01\x08'
ZLIB = type(zlib.decompressobj())


class Error(Exception):
    """The archive can't be read, or uses something the store doesn't check."""


class _Reader:
    def __init__(self, data):
        self.data, self.pos = data, 0

    def byte(self):
        if self.pos >= len(self.data):
            raise Error('its header ends early')
        b = self.data[self.pos]
        self.pos += 1
        return b

    def bytes(self, n):
        if n < 0 or self.pos + n > len(self.data):
            raise Error('its header ends early')
        b = self.data[self.pos:self.pos + n]
        self.pos += n
        return b

    def number(self):
        first = self.byte()
        mask = 0x80
        value = 0
        for i in range(8):
            if first & mask == 0:
                high = first & (mask - 1)
                return value | (high << (8 * i))
            value |= self.byte() << (8 * i)
            mask >>= 1
        return value

    def small(self, limit=1 << 24):
        n = self.number()
        if n > limit:
            raise Error('its header has a count too large to be real (%d)' % n)
        return n

    def bits(self, n):
        out, b, mask = [], 0, 0
        for _ in range(n):
            if mask == 0:
                b, mask = self.byte(), 0x80
            out.append(bool(b & mask))
            mask >>= 1
        return out

    def defined(self, n):
        all_defined = self.byte()
        return [True] * n if all_defined else self.bits(n)

    def digests(self, n):
        out = []
        for d in self.defined(n):
            out.append(struct.unpack('<I', self.bytes(4))[0] if d else None)
        return out


class _Folder:
    def __init__(self):
        self.coders = []          # (id, num_in, num_out, props)
        self.bind_pairs = []      # (in_index, out_index)
        self.packed = []          # in indexes fed by packed streams
        self.unpack_sizes = []
        self.crc = None

    def unpack_size(self):
        bound = {o for _, o in self.bind_pairs}
        for i, size in enumerate(self.unpack_sizes):
            if i not in bound:
                return size
        raise Error('a folder has no output')

    def chain(self):
        """The coders from the one making the folder's output down to the one reading the packed stream."""
        if any(n_in != 1 or n_out != 1 for _, n_in, n_out, _ in self.coders):
            raise Error('it uses %s, which the store can\'t check' % _coder_name(self.coders))
        if len(self.packed) != 1 or len(self.bind_pairs) != len(self.coders) - 1:
            raise Error('it uses a coder layout the store can\'t check')
        bound_out = {o: i for i, o in self.bind_pairs}   # out index -> the in index it feeds
        feeds = {i: o for i, o in self.bind_pairs}      # in index -> the out index feeding it
        # With one in and one out each, coder k's in and out indexes are both k.
        start = [k for k in range(len(self.coders)) if k not in bound_out]
        if len(start) != 1:
            raise Error('it uses a coder layout the store can\'t check')
        order, k, seen = [], start[0], set()
        while True:
            if k in seen:
                raise Error('its coders loop')
            seen.add(k)
            order.append(self.coders[k])
            if k in feeds:
                k = feeds[k]
            else:
                if k != self.packed[0]:
                    raise Error('it uses a coder layout the store can\'t check')
                return order


def _coder_name(coders):
    for cid, n_in, n_out, _ in coders:
        if cid in NAMED:
            return NAMED[cid]
    return 'a coder with several streams'


def _read_folder(r):
    f = _Folder()
    for _ in range(r.small(64)):
        flag = r.byte()
        cid = r.bytes(flag & 0x0F)
        n_in, n_out = (r.small(64), r.small(64)) if flag & 0x10 else (1, 1)
        props = r.bytes(r.small(1 << 16)) if flag & 0x20 else b''
        if flag & 0x80:
            raise Error('it uses an alternative coder, which the store can\'t check')
        f.coders.append((cid, n_in, n_out, props))
    total_out = sum(c[2] for c in f.coders)
    total_in = sum(c[1] for c in f.coders)
    for _ in range(total_out - 1):
        f.bind_pairs.append((r.small(64), r.small(64)))
    n_packed = total_in - len(f.bind_pairs)
    if n_packed < 1:
        raise Error('a folder reads no packed stream')
    if n_packed == 1:
        bound_in = {i for i, _ in f.bind_pairs}
        f.packed = [i for i in range(total_in) if i not in bound_in][:1]
    else:
        f.packed = [r.small(64) for _ in range(n_packed)]
    f._total_out = total_out
    return f


def _read_streams_info(r):
    info = {'pack_pos': 0, 'pack_sizes': [], 'folders': [], 'substreams': None}
    t = r.byte()
    if t == K_PACK_INFO:
        info['pack_pos'] = r.number()
        n = r.small()
        t = r.byte()
        while t != K_END:
            if t == K_SIZE:
                info['pack_sizes'] = [r.number() for _ in range(n)]
            elif t == K_CRC:
                r.digests(n)
            else:
                raise Error('its pack info has an unknown property')
            t = r.byte()
        t = r.byte()
    if t == K_UNPACK_INFO:
        if r.byte() != K_FOLDER:
            raise Error('its unpack info has no folders')
        n = r.small()
        if r.byte() != 0:
            raise Error('it keeps its folders elsewhere, which the store can\'t read')
        folders = [_read_folder(r) for _ in range(n)]
        if r.byte() != K_CODERS_UNPACK_SIZE:
            raise Error('its unpack info has no sizes')
        for f in folders:
            f.unpack_sizes = [r.number() for _ in range(f._total_out)]
        t = r.byte()
        while t != K_END:
            if t == K_CRC:
                for f, crc in zip(folders, r.digests(n)):
                    f.crc = crc
            else:
                raise Error('its unpack info has an unknown property')
            t = r.byte()
        info['folders'] = folders
        t = r.byte()
    if t == K_SUBSTREAMS:
        folders = info['folders']
        counts = [1] * len(folders)
        sizes, crcs = None, None
        t = r.byte()
        if t == K_NUM_UNPACK_STREAM:
            counts = [r.small() for _ in folders]
            t = r.byte()
        if t == K_SIZE:
            sizes = []
            for f, c in zip(folders, counts):
                if c == 0:
                    continue
                part = [r.number() for _ in range(c - 1)]
                rest = f.unpack_size() - sum(part)
                if rest < 0:
                    raise Error('its stream sizes don\'t add up')
                sizes.append(part + [rest])
            t = r.byte()
        if sizes is None:
            sizes = [[f.unpack_size()] for f, c in zip(folders, counts) if c]
        while t != K_END:
            if t == K_CRC:
                unknown = sum(c for f, c in zip(folders, counts) if not (c == 1 and f.crc is not None))
                crcs = r.digests(unknown)
            else:
                raise Error('its substreams info has an unknown property')
            t = r.byte()
        streams, it = [], iter(crcs or [])
        si = 0
        for f, c in zip(folders, counts):
            if c == 0:
                streams.append([])
                continue
            fs = []
            for size in sizes[si]:
                crc = f.crc if c == 1 and f.crc is not None else next(it, None)
                fs.append((size, crc))
            si += 1
            streams.append(fs)
        info['substreams'] = streams
        t = r.byte()
    if info['substreams'] is None:
        info['substreams'] = [[(f.unpack_size(), f.crc)] for f in info['folders']]
    if t != K_END:
        raise Error('its streams info has an unknown property')
    return info


def _decoder(folder):
    chain = folder.chain()
    ids = [c[0] for c in chain]
    if len(chain) == 1 and ids[0] == COPY:
        return None
    if len(chain) == 1 and ids[0] == BZIP2:
        return bz2.BZ2Decompressor()
    if len(chain) == 1 and ids[0] == DEFLATE:
        return zlib.decompressobj(-15)
    filters = []
    for cid, _, _, props in chain:
        if cid not in FILTERS:
            raise Error('it uses %s, which the store can\'t check'
                        % NAMED.get(cid, 'the coder %s' % (cid.hex() or '(none)')))
        fid = FILTERS[cid]
        try:
            filters.append(lzma._decode_filter_properties(fid, props))  # noqa: SLF001 - the stdlib's own decoder
        except (lzma.LZMAError, ValueError) as e:
            raise Error('its coder properties are invalid (%s)' % e) from None
    if filters[-1]['id'] not in (lzma.FILTER_LZMA1, lzma.FILTER_LZMA2):
        raise Error('its coders end in a filter, not a compressor')
    try:
        return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=filters)
    except (lzma.LZMAError, ValueError) as e:
        raise Error('the store can\'t decode its coders (%s)' % e) from None


def _decode(f, start, packed_size, folder, sink):
    """Decodes one folder from the file f, packed at start, giving its output to sink(bytes) as it comes."""
    left_out = folder.unpack_size()
    dec = _decoder(folder)
    f.seek(start)
    left_in = packed_size

    def more():
        nonlocal left_in
        chunk = f.read(min(CHUNK, left_in)) if left_in > 0 else b''
        left_in -= len(chunk)
        return chunk

    while left_out > 0:
        limit = min(CHUNK, left_out)
        try:
            if dec is None:
                out = more()[:left_out]
            elif isinstance(dec, ZLIB):
                out = dec.decompress(dec.unconsumed_tail or more(), limit)
            else:
                # Read more only when the decoder asks, so its buffer stays small.
                out = dec.decompress(more() if dec.needs_input else b'', max_length=limit)
        except (lzma.LZMAError, OSError, EOFError, zlib.error) as e:
            raise Error('its data is damaged (%s)' % e) from None
        if not out:
            stuck = dec is None or dec.eof or (left_in <= 0 and (
                not dec.unconsumed_tail if isinstance(dec, ZLIB) else dec.needs_input))
            if stuck:
                break
            continue
        left_out -= len(out)
        sink(out)
    if left_out > 0:
        raise Error('its data ends early')


def read(path, want=(), max_unpacked=None):
    """The archive at path -> {'files': [(name, size, is_dir)], 'unpacked': total, 'heads': {name: first 4 bytes}}.
    want: the names (as stored, with "/") whose first bytes to give, or a test of a name. Every stream is decoded and its CRC checked.
    Error when it can't be read or uses a coder the store doesn't check."""
    with open(path, 'rb') as f:
        head = f.read(32)
        if len(head) < 32 or head[:6] != MAGIC:
            raise Error('it isn\'t a 7z archive')
        if struct.unpack('<I', head[8:12])[0] != zlib.crc32(head[12:32]):
            raise Error('its start header is damaged')
        offset, size, crc = struct.unpack('<QQI', head[12:32])
        if size == 0:
            return {'files': [], 'unpacked': 0, 'heads': {}}
        if size > MAX_HEADER:
            raise Error('its header is too large')
        f.seek(32 + offset)
        data = f.read(size)
        if len(data) != size or zlib.crc32(data) != crc:
            raise Error('its header is damaged')
        for _ in range(4):
            r = _Reader(data)
            t = r.byte()
            if t == K_HEADER:
                break
            if t != K_ENCODED_HEADER:
                raise Error('its header is of an unknown kind')
            info = _read_streams_info(r)
            if len(info['folders']) != 1:
                raise Error('its encoded header isn\'t one folder')
            folder = info['folders'][0]
            if folder.unpack_size() > MAX_HEADER:
                raise Error('its header is too large')
            parts = []
            _decode(f, 32 + info['pack_pos'], sum(info['pack_sizes'][:1]), folder, parts.append)
            data = b''.join(parts)
            if folder.crc is not None and zlib.crc32(data) != folder.crc:
                raise Error('its header is damaged')
        else:
            raise Error('its header is encoded too many times')

        main = {'pack_pos': 0, 'pack_sizes': [], 'folders': [], 'substreams': []}
        t = r.byte()
        if t == K_ARCHIVE_PROPERTIES:
            while True:
                if r.byte() == K_END:
                    break
                r.bytes(r.small())
            t = r.byte()
        if t == K_ADDITIONAL_STREAMS:
            raise Error('it has additional streams, which the store can\'t read')
        if t == K_MAIN_STREAMS:
            main = _read_streams_info(r)
            t = r.byte()
        names, empty_stream, empty_file, n_files = [], [], [], 0
        if t == K_FILES:
            n_files = r.small()
            empty_stream, empty_file = [False] * n_files, None
            while True:
                pt = r.byte()
                if pt == K_END:
                    break
                psize = r.number()
                body = _Reader(r.bytes(psize))
                if pt == K_EMPTY_STREAM:
                    empty_stream = body.bits(n_files)
                elif pt == K_EMPTY_FILE:
                    empty_file = body.bits(sum(empty_stream))
                elif pt == K_NAME:
                    if body.byte() != 0:
                        raise Error('it keeps its names elsewhere, which the store can\'t read')
                    raw = body.data[1:]
                    try:
                        text = raw.decode('utf-16-le')
                    except UnicodeDecodeError:
                        raise Error('its file names aren\'t readable') from None
                    names = text.split('\x00')[:n_files]
            t = r.byte()
        if t != K_END:
            raise Error('its header has an unknown property')
        if len(names) != n_files:
            raise Error('its file names are missing')
        if empty_file is None:
            empty_file = [False] * sum(empty_stream)

        # The streams, in order, belong to the files that have one.
        streams = [(fi, s) for fi, fs in enumerate(main['substreams']) for s in fs]
        files, heads, total = [], {}, 0
        stream_of = {}
        si = ei = 0
        for i in range(n_files):
            name = names[i].replace('\\', '/')
            if empty_stream[i]:
                is_dir = not empty_file[ei]
                ei += 1
                files.append((name, 0, is_dir))
            else:
                if si >= len(streams):
                    raise Error('it has more files than streams')
                stream_of[si] = name
                files.append((name, streams[si][1][0], False))
                total += streams[si][1][0]
                si += 1
        # Folders are decoded whole, whatever their files say, so their own sizes count too.
        total = max(total, sum(fo.unpack_size() for fo in main['folders']))
        if max_unpacked is not None and total > max_unpacked:
            raise Error('it is larger than %d MB unpacked' % (max_unpacked >> 20))
        if not callable(want):
            wanted = {w.lower() for w in want}
            want = lambda n: n.lower() in wanted  # noqa: E731

        # Decode every folder, splitting its output into the files' streams and checking each CRC.
        pos = 32 + main['pack_pos']
        pack_index = 0
        si = 0
        for fi, folder in enumerate(main['folders']):
            n_pack = len(folder.packed)
            packed_size = sum(main['pack_sizes'][pack_index:pack_index + n_pack])
            fstreams = main['substreams'][fi] if fi < len(main['substreams']) else []
            state = {'k': 0, 'left': fstreams[0][0] if fstreams else 0, 'crc': 0, 'all': 0, 'si': si}

            def sink(out, state=state, fstreams=fstreams):
                state['all'] = zlib.crc32(out, state['all'])
                while out:
                    k = state['k']
                    if k >= len(fstreams):
                        return
                    take = out[:state['left']]
                    out = out[len(take):]
                    name = stream_of.get(state['si'] + k)
                    if name is not None and want(name):
                        have = heads.get(name, b'')
                        if len(have) < 4:
                            heads[name] = have + take[:4 - len(have)]
                    state['crc'] = zlib.crc32(take, state['crc'])
                    state['left'] -= len(take)
                    if state['left'] == 0:
                        expected = fstreams[k][1]
                        if expected is not None and expected != state['crc']:
                            raise Error('%s fails its CRC' % (stream_of.get(state['si'] + k) or 'a file'))
                        state['k'] += 1
                        state['crc'] = 0
                        if state['k'] < len(fstreams):
                            state['left'] = fstreams[state['k']][0]
                            if state['left'] == 0:
                                continue

            # Zero-length streams at the start finish at once.
            while state['k'] < len(fstreams) and state['left'] == 0:
                state['k'] += 1
                if state['k'] < len(fstreams):
                    state['left'] = fstreams[state['k']][0]
            _decode(f, pos, packed_size, folder, sink)
            if folder.crc is not None and len(fstreams) != 1 and state['all'] != folder.crc:
                raise Error('a folder fails its CRC')
            pos += packed_size
            pack_index += n_pack
            si += len(fstreams)
    return {'files': files, 'unpacked': total, 'heads': heads}
