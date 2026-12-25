"""
UE4 LocRes Optimized format parser and replacer.
Replaces Hungarian text in Game.locres with Romanian translations from ro_data.lua.
"""
import struct
import sys
import os

# LocRes magic bytes (16 bytes)
LOCRES_MAGIC = bytes([
    0x0E, 0x14, 0x74, 0x75, 0x67, 0x4A, 0x03, 0xFC,
    0x4A, 0x15, 0x90, 0x9D, 0xC3, 0x37, 0x7F, 0x1B
])

# CRC32 table (IEEE 802.3)
CRC32_TABLE = []
for i in range(256):
    crc = i
    for _ in range(8):
        if crc & 1:
            crc = (crc >> 1) ^ 0xEDB88320
        else:
            crc >>= 1
    CRC32_TABLE.append(crc)

def crc32_str(s):
    """CRC32 of a string (matching UE4 StrCrc32)."""
    crc = 0xFFFFFFFF
    for ch in s:
        crc = (crc >> 8) ^ CRC32_TABLE[(crc & 0xFF) ^ ord(ch)]
    return crc ^ 0xFFFFFFFF


def read_unreal_string(data, offset):
    """Read a UE4 FString from binary data. Returns (string, new_offset)."""
    length = struct.unpack_from('<i', data, offset)[0]
    offset += 4

    if length == 0:
        return '', offset
    elif length > 0:
        # ASCII/UTF-8
        result = data[offset:offset + length].decode('ascii', errors='replace')
        offset += length
    else:  # length < 0
        # UTF-16-LE (length is negative char count)
        byte_len = length * -2
        result = data[offset:offset + byte_len].decode('utf-16-le', errors='replace')
        offset += byte_len

    # Trim null terminator
    result = result.rstrip('\0')
    return result, offset


def write_unreal_string(s):
    """Encode a string in UE4 FString format. Returns bytes."""
    s_null = s + '\0'

    # Check if ASCII-compatible
    try:
        ascii_data = s_null.encode('ascii')
        # All chars <= 127
        return struct.pack('<i', len(ascii_data)) + ascii_data
    except UnicodeEncodeError:
        utf16_data = s_null.encode('utf-16-le')
        char_count = len(s_null)  # number of chars
        return struct.pack('<i', -char_count) + utf16_data


class LocresEntry:
    """A single localized string entry."""
    def __init__(self, namespace, key, source_hash, string_idx, ns_hash=None, key_hash=None):
        self.namespace = namespace
        self.key = key
        self.source_hash = source_hash
        self.string_idx = string_idx
        self.ns_hash = ns_hash      # Original namespace hash from file (CRC32 or CityHash64)
        self.key_hash = key_hash    # Original key hash from file (CRC32 or CityHash64)

    def __repr__(self):
        return f"LocresEntry(ns={self.namespace}, key={self.key}, idx={self.string_idx})"


class LocresFile:
    """Parsed UE4 .locres file (Optimized format)."""

    def __init__(self):
        self.version = 0          # LocresVersion enum
        self.entries_count = 0    # From header (Optimized only)
        self.namespaces_raw = []  # Raw namespace data for reconstruction
        self.entries = []         # All (namespace, key, string_idx) in order
        self.string_table = []    # All localized strings

    def load(self, path):
        """Parse a .locres file."""
        with open(path, 'rb') as f:
            data = f.read()

        offset = 0

        # Magic
        magic = data[offset:offset + 16]
        offset += 16

        if magic == LOCRES_MAGIC:
            self.version = data[offset]
            offset += 1
            print(f"  LocRes version: {self.version} (0=Legacy, 1=Compact, 2=Optimized, 3=Optimized_CityHash64_UTF16)")
        else:
            self.version = 0  # Legacy
            offset = 0  # Reset for legacy
            print(f"  LocRes version: Legacy (no magic)")

        if self.version >= 2:  # Optimized
            # Read string table offset
            string_table_offset = struct.unpack_from('<q', data, offset)[0]
            offset += 8

            # Read entries count
            self.entries_count = struct.unpack_from('<i', data, offset)[0]
            offset += 4

            print(f"  String table offset: {string_table_offset}")
            print(f"  Entries count: {self.entries_count}")
        elif self.version == 1:  # Compact
            string_table_offset = struct.unpack_from('<q', data, offset)[0]
            offset += 8

        # Namespace count
        namespace_count = struct.unpack_from('<i', data, offset)[0]
        offset += 4
        print(f"  Namespace count: {namespace_count}")

        # Store namespace start offset for reconstruction
        ns_start_offset = offset

        # Parse namespaces and entries
        for ns_idx in range(namespace_count):
            ns_data_offset = offset

            # Optional namespace hash (Optimized)
            ns_hash = None
            if self.version >= 2:
                ns_hash = struct.unpack_from('<I', data, offset)[0]
                offset += 4

            # Namespace name
            ns_name, offset = read_unreal_string(data, offset)

            # Key count
            key_count = struct.unpack_from('<i', data, offset)[0]
            offset += 4

            ns_keys = []
            for k_idx in range(key_count):
                # Optional key hash (Optimized)
                key_hash = None
                if self.version >= 2:
                    key_hash = struct.unpack_from('<I', data, offset)[0]
                    offset += 4

                # Key name
                key_name, offset = read_unreal_string(data, offset)

                # Source string hash
                source_hash = struct.unpack_from('<I', data, offset)[0]
                offset += 4

                # String table index
                string_idx = struct.unpack_from('<i', data, offset)[0]
                offset += 4

                entry = LocresEntry(ns_name, key_name, source_hash, string_idx,
                                     ns_hash=ns_hash, key_hash=key_hash)
                ns_keys.append(entry)
                self.entries.append(entry)

            # Store raw namespace data
            ns_raw_len = offset - ns_data_offset
            self.namespaces_raw.append({
                'name': ns_name,
                'hash': ns_hash,
                'keys': ns_keys,
                'data_offset': ns_data_offset,
                'data_len': ns_raw_len,
            })

        # Parse string table
        if self.version >= 1:  # Compact or Optimized
            offset = string_table_offset

            string_count = struct.unpack_from('<i', data, offset)[0]
            offset += 4
            print(f"  String table count: {string_count}")

            for i in range(string_count):
                s, offset = read_unreal_string(data, offset)
                if self.version >= 2:
                    ref_count = struct.unpack_from('<i', data, offset)[0]
                    offset += 4
                self.string_table.append(s)
        else:
            # Legacy: strings are inline, no string table
            pass

        self._raw_data = data
        self._ns_start_offset = ns_start_offset
        print(f"  Total entries: {len(self.entries)}")
        print(f"  Total strings: {len(self.string_table)}")

    def replace_strings(self, replacements):
        """
        Replace strings in the string table.
        replacements: list of (position_index, new_text) tuples.
        position_index is the flattened entry position (0-based).
        """
        replaced_count = 0
        # Map from string table index to list of (position, new_text)
        # Because multiple entries can share the same string table entry
        str_index_replacements = {}

        for pos, new_text in replacements:
            if pos < len(self.entries):
                entry = self.entries[pos]
                old_idx = entry.string_idx
                if old_idx not in str_index_replacements:
                    str_index_replacements[old_idx] = []
                str_index_replacements[old_idx].append((pos, new_text))

        # Apply replacements to string table
        for str_idx, replacements_list in str_index_replacements.items():
            if str_idx < len(self.string_table):
                old_text = self.string_table[str_idx]
                # Use first replacement (assumes identical Hungarian → identical Romanian)
                new_text = replacements_list[0][1]
                self.string_table[str_idx] = new_text
                replaced_count += 1

        print(f"  Replaced {replaced_count} string table entries (covering {len(replacements)} positions)")
        return replaced_count

    def save(self, path):
        """Write the modified .locres file."""
        output = bytearray()

        # Header
        output.extend(LOCRES_MAGIC)
        output.append(self.version)

        # Placeholder for string table offset and entries count
        str_offset_pos = len(output)
        output.extend(struct.pack('<q', 0))  # placeholder
        output.extend(struct.pack('<i', self.entries_count))

        # Namespace count
        output.extend(struct.pack('<i', len(self.namespaces_raw)))

        # Write namespaces and entries
        for ns in self.namespaces_raw:
            # Namespace hash (Optimized)
            if self.version >= 2:
                output.extend(struct.pack('<I', ns['hash']))

            # Namespace name
            output.extend(write_unreal_string(ns['name']))

            # Key count
            output.extend(struct.pack('<i', len(ns['keys'])))

            for entry in ns['keys']:
                # Key hash (Optimized)
                if self.version >= 2:
                    output.extend(struct.pack('<I', entry.key_hash))

                # Key name
                output.extend(write_unreal_string(entry.key))

                # Source string hash
                output.extend(struct.pack('<I', entry.source_hash))

                # String table index
                output.extend(struct.pack('<i', entry.string_idx))

        # Compute ref counts efficiently (single pass over entries)
        ref_counts = {}
        for entry in self.entries:
            idx = entry.string_idx
            ref_counts[idx] = ref_counts.get(idx, 0) + 1

        # String table
        string_table_offset = len(output)
        output.extend(struct.pack('<i', len(self.string_table)))

        if self.version >= 2:  # Optimized
            for i, s in enumerate(self.string_table):
                output.extend(write_unreal_string(s))
                output.extend(struct.pack('<i', ref_counts.get(i, 1)))
        elif self.version == 1:  # Compact
            for s in self.string_table:
                output.extend(write_unreal_string(s))

        # Fix string table offset placeholder
        struct.pack_into('<q', output, str_offset_pos, string_table_offset)

        with open(path, 'wb') as f:
            f.write(output)

        print(f"  Saved {len(output)} bytes to {path}")


def load_ro_data_lua(path):
    """Load ro_data.lua and return a dict mapping position → Romanian text."""
    print(f"Loading ro_data.lua from {path}...")

    # ro_data.lua is a Lua file with format: return {[0]="text", [1]="text", ...}
    with open(path, 'r', encoding='utf-8') as f:
        content = f.read()

    # Simple parser for the Lua table format
    # Format: [index] = "text",
    import re

    ro_data = {}
    # Pattern: [NUMBER] = "TEXT",
    pattern = re.compile(r'\[(\d+)\]\s*=\s*"((?:[^"\\]|\\.)*)"')

    for match in pattern.finditer(content):
        idx = int(match.group(1))
        text = match.group(2)
        # Unescape Lua string escapes
        text = text.replace('\\"', '"')
        text = text.replace('\\n', '\n')
        text = text.replace('\\t', '\t')
        text = text.replace('\\\\', '\\')
        ro_data[idx] = text

    print(f"  Loaded {len(ro_data)} Romanian translations")
    return ro_data


def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python locres_tool.py decode <locres_path>")
        print("  python locres_tool.py replace <locres_path> <ro_data.lua> <output_path>")
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == 'decode':
        locres_path = sys.argv[2]
        print(f"Decoding: {locres_path}")
        locres = LocresFile()
        locres.load(locres_path)

        # Print first 20 entries as sample (no text preview to avoid encoding issues)
        print("\n--- First 20 entries ---")
        for i, entry in enumerate(locres.entries[:20]):
            print(f"  [{i}] {entry.namespace}/{entry.key} (str_idx={entry.string_idx})")

        # Print entry at position 0
        if locres.entries:
            e = locres.entries[0]
            t = locres.string_table[e.string_idx]
            print(f"\n  Entry [0]: ns={e.namespace}, key={e.key}")
            print(f"  Text [0]: \"{t[:200]}\"")

    elif cmd == 'replace':
        locres_path = sys.argv[2]
        ro_data_path = sys.argv[3]
        output_path = sys.argv[4]

        print(f"Loading .locres: {locres_path}")
        locres = LocresFile()
        locres.load(locres_path)

        ro_data = load_ro_data_lua(ro_data_path)

        # Build replacements: position → Romanian text
        replacements = []
        for pos in ro_data:
            if pos < len(locres.entries):
                replacements.append((pos, ro_data[pos]))

        print(f"  {len(replacements)} positions will be replaced")

        # Show summary only
        if replacements:
            pos0 = replacements[0][0]
            if pos0 < len(locres.entries):
                entry = locres.entries[pos0]
                print(f"  First entry [{pos0}]: ns={entry.namespace}, key={entry.key}")
            print(f"  Last entry  [{replacements[-1][0]}]: replacing with Romanian text")

        # Apply replacements
        locres.replace_strings(replacements)

        # Save
        locres.save(output_path)
        print(f"\nDone! Output: {output_path}")

    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)


if __name__ == '__main__':
    main()
