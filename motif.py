import sys
import random
from mido import MidiFile, MidiTrack, Message, MetaMessage
from gm_instruments import GM_INSTRUMENTS

TICKS_PER_BEAT = 480

NOTE_OFFSETS = {
    'C': 0, 'C#': 1, 'Db': 1,
    'D': 2, 'D#': 3, 'Eb': 3,
    'E': 4,
    'F': 5, 'F#': 6, 'Gb': 6,
    'G': 7, 'G#': 8, 'Ab': 8,
    'A': 9, 'A#': 10, 'Bb': 10,
    'B': 11
}

VOLUME_MAP = {
    "ppp": 15, "pp": 30, "p": 45, "mp": 60, "mf": 75, "f": 90, "ff": 105, "fff": 127,
    "piano": 45, "forte": 90
}

DRUM_CHANNEL = 9
DRUM_MAP = {"kick": 36, "snare": 38, "hihat": 42}

CHORD_QUALITIES = {
    "maj": [0, 4, 7],
    "min": [0, 3, 7],
    "dim": [0, 3, 6],
    "aug": [0, 4, 8]
}


# ---------------------------------------------------
# Utility
# ---------------------------------------------------

def note_to_midi(note):
    if note.lower() in ["rest", "z"]:
        return None
    if note in DRUM_MAP:
        return DRUM_MAP[note]

    if len(note) > 1 and note[1] in ['#', 'b']:
        pitch = note[:2]
        octave_str = note[2:]
    else:
        pitch = note[0]
        octave_str = note[1:]

    octave = int(octave_str) if octave_str else 4
    return 12 * (octave + 1) + NOTE_OFFSETS[pitch]


def midi_to_note(midi):
    pc_to_name = {
        0: 'C', 1: 'C#', 2: 'D', 3: 'D#', 4: 'E', 5: 'F', 
        6: 'F#', 7: 'G', 8: 'G#', 9: 'A', 10: 'A#', 11: 'B'
    }
    octave = midi // 12 - 1
    pc = midi % 12
    return f"{pc_to_name[pc]}{octave}"


def expand_note_or_chord(token):
    """
    Returns a list of note names. 
    Supports single notes and chords: root.quality.inversion (e.g., C4.maj.0)
    """
    if '.' not in token:
        return [token]
    
    parts = token.split('.')
    if len(parts) != 3:
        return [token]
    
    root, quality, inversion = parts
    if quality not in CHORD_QUALITIES:
        return [token]
    
    try:
        inv = int(inversion)
    except ValueError:
        return [token]
        
    root_midi = note_to_midi(root)
    steps = CHORD_QUALITIES[quality]
    
    # Apply inversion
    # For a triad [0, 4, 7]:
    # inv 0: [0, 4, 7]
    # inv 1: [4, 7, 12]
    # inv 2: [7, 12, 16]
    # Logic: rotated = steps[inv:] + [s+12 for s in steps[:inv]]
    # Handle inv > 2? Just mod it.
    inv = inv % len(steps)
    chord_steps = steps[inv:] + [s + 12 for s in steps[:inv]]
    
    return [midi_to_note(root_midi + step) for step in chord_steps]


def duration_to_ticks(dur):
    if '/' in dur:
        num, den = dur.split('/')
        beats = float(num) / float(den) * 4
    else:
        beats = float(dur)
    return int(beats * TICKS_PER_BEAT)


def note_to_abc(note):
    if isinstance(note, list):
        return "[" + "".join(note_to_abc(n) for n in note) + "]"
    if note.lower() in ["rest", "z"]:
        return "z"
    if note in DRUM_MAP:
        # Map drums to some notes in ABC (standard GM drums mapped to notes)
        if note == "kick": return "C,"
        if note == "snare": return "D,"
        if note == "hihat": return "G,"
        return "C,"

    # C4 is middle C in many systems, which is 'C' in ABC.
    # MIDI 60 -> C
    # MIDI 72 -> c
    # MIDI 48 -> C,
    midi = note_to_midi(note)
    pc = midi % 12
    octave = (midi // 12) - 1 # 4 for C4 (60)
    
    names = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B']
    base = names[pc]
    
    if octave == 4: return base
    if octave > 4: return base.lower() + ("'" * (octave - 5))
    return base + ("," * (4 - octave))

def duration_to_abc(dur):
    """
    ABC notation's duration suffix is relative to L field (default 1/4).
    1/4 -> ""; 1/2 -> "2"; 1/8 -> "/2"; 1 -> "4"
    """
    if '/' in dur:
        num, den = dur.split('/')
        val = float(num) / float(den)
    else:
        val = float(dur)
    
    abc_factor = val / 0.25
    if abc_factor == 1.0: return ""
    if abc_factor == 0.5: return "/2"
    if abc_factor == 0.25: return "/4"
    if abc_factor == 2.0: return "2"
    if abc_factor == 4.0: return "4"
    if abc_factor.is_integer(): return str(int(abc_factor))
    return str(abc_factor)


# ---------------------------------------------------
# Data Classes
# ---------------------------------------------------

class Stack:
    def __init__(self, name, instrument="piano", channel=0):
        self.name = name
        self.instrument = instrument
        self.channel = DRUM_CHANNEL if instrument == "drums" else channel


class Measure:
    def __init__(self, number):
        self.number = number
        self.stacks = {}  # stack_name -> [(note,dur)]


# ---------------------------------------------------
# Interpreter
# ---------------------------------------------------

class MotifInterpreter:

    def __init__(self, debug=False):
        self.debug = debug
        self.tempo = 120
        self.timesig_num = 4
        self.timesig_den = 4
        self.key = "C"
        self.stacks = {}
        self.variables = {}
        self.measures = {}
        self.current_measure = None
        self.stack_volumes = {} # stack_name -> velocity (0-127)

        self.loop_stack = []
        self.recording_loop = False

    # ---------------------
    def trace(self, msg):
        if self.debug:
            print("[TRACE]", msg)

    # ---------------------
    def _parse_volume_tokens(self, stack_name, tokens, start_index):
        """
        Parses volume tokens and updates self.stack_volumes[stack_name].
        Returns the next index to continue parsing from.
        """
        i = start_index
        if i >= len(tokens):
            return i

        current_velocity = self.stack_volumes.get(stack_name, 100)
        mode = "set"
        
        token = tokens[i]
        if token == "up":
            mode = "up"
            i += 1
        elif token == "down":
            mode = "down"
            i += 1
            
        if i >= len(tokens):
            return i
            
        vol_val = tokens[i]
        if vol_val in VOLUME_MAP:
            velocity = VOLUME_MAP[vol_val]
        else:
            try:
                # Value is on 0-100 scale, map to 0-127
                # Use resolve_value in case it's a variable
                resolved = self.resolve_value(vol_val)
                velocity = int((float(resolved) / 100.0) * 127)
            except (ValueError, TypeError):
                velocity = 100

        if mode == "up":
            new_velocity = current_velocity + velocity
        elif mode == "down":
            new_velocity = current_velocity - velocity
        else:
            new_velocity = velocity

        self.stack_volumes[stack_name] = max(0, min(127, new_velocity))
        return i + 1

    def resolve_value(self, val):
        if val in self.variables:
            return self.variables[val]
        try:
            return int(val)
        except ValueError:
            return val

    def evaluate_expression(self, tokens):
        # Very simple: var = var + 1
        # tokens: ['measureNum', '+', '1']
        left = self.resolve_value(tokens[0])
        if len(tokens) == 1:
            return left
        
        op = tokens[1]
        right = self.resolve_value(tokens[2])
        
        if op == '+': return left + right
        if op == '-': return left - right
        if op == '*': return left * right
        if op == '/': return left // right
        return left

    # ---------------------
    def transpose(self, note, steps):
        if isinstance(note, list):
            return [self.transpose(n, steps) for n in note]
        if note.lower() in ["rest", "z"]:
            return note
        midi = note_to_midi(note)
        midi += steps
        octave = midi // 12 - 1
        pc = midi % 12
        
        # Reverse mapping of pitch classes
        pc_to_name = {
            0: 'C', 1: 'C#', 2: 'D', 3: 'D#', 4: 'E', 5: 'F', 
            6: 'F#', 7: 'G', 8: 'G#', 9: 'A', 10: 'A#', 11: 'B'
        }
        name = pc_to_name.get(pc, 'C')
        return f"{name}{octave}"

    # ---------------------
    # ---------------------
    def _resolve_motif_chain(self, tokens, i):
        """
        Resolves a motif potentially followed by transforms.
        Returns (notes, next_idx)
        """
        if i >= len(tokens):
            return [], i

        token = tokens[i]
        notes = []

        if token == "choose":
            # tokens[i] is 'choose', tokens[i+1] is '('
            i += 2
            args_tokens = []
            depth = 0
            while i < len(tokens):
                if tokens[i] == '(': depth += 1
                elif tokens[i] == ')':
                    if depth == 0:
                        break
                    depth -= 1
                args_tokens.append(tokens[i])
                i += 1
            i += 1 # skip ')'
            
            # Split args_tokens by ',' at depth 0
            args = []
            current = []
            d = 0
            for t in args_tokens:
                if t == '(': d += 1
                elif t == ')': d -= 1
                elif t == ',' and d == 0:
                    args.append(current)
                    current = []
                    continue
                current.append(t)
            if current:
                args.append(current)

            choices = []
            weights = []
            for arg in args:
                if not arg: continue
                try:
                    # check if first token is a float for weight
                    w = float(arg[0])
                    weights.append(w)
                    choices.append(arg[1:])
                except (ValueError, IndexError):
                    weights.append(1.0)
                    choices.append(arg)
            
            selected_tokens = random.choices(choices, weights=weights)[0]
            notes, _ = self._resolve_motif_chain(selected_tokens, 0)

        elif token == "[":
            j = i + 1
            motif_tokens = []
            while j < len(tokens) and tokens[j] != "]":
                motif_tokens.append(tokens[j])
                j += 1
            
            motif = []
            k = 0
            while k < len(motif_tokens):
                motif.append((expand_note_or_chord(motif_tokens[k]), motif_tokens[k+1]))
                k += 2
            notes = motif
            i = j + 1 # skip ]
        
        elif token in self.variables and isinstance(self.variables[token], list):
            notes = self.variables[token]
            i += 1
        
        else:
            # Fallback for single note duration pair or nothing
            if i + 1 < len(tokens):
                try:
                    # check if next token is a duration
                    if '/' in tokens[i+1] or tokens[i+1].isdigit():
                        notes = [(expand_note_or_chord(tokens[i]), tokens[i+1])]
                        i += 2
                except:
                    pass
        
        # Look for transforms
        transforms = []
        while i < len(tokens):
            if tokens[i] in ["up", "down", "multiply", "mutate"]:
                if i + 1 < len(tokens):
                    val = self.resolve_value(tokens[i + 1])
                    transforms.append((tokens[i], val))
                    i += 2
                else:
                    break
            elif tokens[i] == "backwards":
                transforms.append(("backwards", None))
                i += 1
            else:
                break
        
        return self.apply_transforms(notes, transforms), i

    def apply_transforms(self, notes, transforms):
        # Sequence-level and note-level transforms applied in order
        for t, val in transforms:
            if t == "backwards":
                notes = notes[::-1]
                continue
            
            if t == "mutate":
                new_notes = []
                prob = val / 100.0
                durations = ["1/1", "1/2", "1/4", "1/8", "1/16"]
                
                for n, d in notes:
                    if (isinstance(n, str) and n.lower() in ["rest", "z"]) or random.random() > prob:
                        new_notes.append((n, d))
                        continue
                        
                    # Mutate pitch or duration
                    if random.choice(["pitch", "dur"]) == "pitch":
                        # Pitch shift ±1 or ±2
                        shift = random.choice([-2, -1, 1, 2])
                        n = self.transpose(n, shift)
                    else:
                        # Duration shift ±1 step in the common durations list
                        try:
                            # Normalize durations (handles 0.25 vs 1/4)
                            # Actually let's just use the string list
                            if d in durations:
                                idx = durations.index(d)
                                shift = random.choice([-1, 1])
                                new_idx = max(0, min(len(durations) - 1, idx + shift))
                                d = durations[new_idx]
                        except ValueError:
                            pass
                    new_notes.append((n, d))
                notes = new_notes
                continue

            new_notes = []
            for n, d in notes:
                new_note = n
                new_dur = d
                if t == "up":
                    new_note = self.transpose(new_note, val)
                elif t == "down":
                    new_note = self.transpose(new_note, -val)
                elif t == "multiply":
                    new_dur = str(float(new_dur) * val) if '/' not in new_dur else new_dur
                new_notes.append((new_note, new_dur))
            notes = new_notes
        return notes

    # ---------------------
    def parse_line(self, line):
        line = line.strip()
        self.trace(line)
        # Normalize brackets, parentheses, colons and commas to be separate tokens
        line = line.replace('[', ' [ ').replace(']', ' ] ').replace(':', ' : ')
        line = line.replace('(', ' ( ').replace(')', ' ) ').replace(',', ' , ')
        
        if not line or line.startswith("#"):
            return

        tokens = line.split()

        # ---------------- LOOP START ----------------
        if tokens[0] == "for":
            var = tokens[1]
            start, end = tokens[3].split("..")
            loop = {
                "var": var,
                "start": self.resolve_value(start),
                "end": self.resolve_value(end),
                "lines": []
            }
            self.loop_stack.append(loop)
            self.recording_loop = True
            return

        # ---------------- LOOP END ----------------
        if tokens[0] == "endfor":
            loop = self.loop_stack.pop()
            if not self.loop_stack:
                self.recording_loop = False

            for i in range(loop["start"], loop["end"] + 1):
                self.variables[loop["var"]] = i
                for l in loop["lines"]:
                    self.parse_line(l)
            return

        # If recording loop body
        if self.recording_loop:
            self.loop_stack[-1]["lines"].append(line)
            return

        # ---------------- NORMAL EXECUTION ----------------

        if tokens[0] == "timesig":
            num, den = tokens[1].split('/')
            self.timesig_num = int(num)
            self.timesig_den = int(den)
            return

        if tokens[0] == "seed":
            random.seed(int(tokens[1]))
            return

        if tokens[0] == "tempo":
            self.tempo = int(tokens[1])
            return

        if tokens[0] == "key":
            self.key = tokens[1]
            return

        if tokens[0] == "stack":
            name = tokens[1]
            instr = tokens[2] if len(tokens) > 2 else "piano"
            channel = len([s for s in self.stacks.values() if s.instrument != "drums"])
            self.stacks[name] = Stack(name, instr, channel)
            return

        if tokens[0] == "let":
            var = tokens[1]
            # Try parsing as a numeric expression first if it doesn't look like a motif
            if len(tokens) > 3 and tokens[2] == "=":
                expr_start = tokens[3]
                if expr_start not in ["choose", "["] and expr_start not in self.variables:
                    # If it's a number or it's followed by math ops
                    if expr_start.isdigit() or (len(tokens) > 5 and tokens[4] in ["+", "-", "*", "/"]):
                        try:
                            self.variables[var] = self.evaluate_expression(tokens[3:])
                            return
                        except:
                            pass
            
            # Use _resolve_motif_chain to handle variables, inline motifs, and choose
            notes, _ = self._resolve_motif_chain(tokens, 3)
            self.variables[var] = notes
            return

        if len(tokens) < 2:
            return

        # Stack-level volume: "melody : volume forte" or "melody : volume up 10"
        if len(tokens) >= 4 and tokens[1] == ":" and tokens[2] == "volume":
            self._parse_volume_tokens(tokens[0], tokens, 3)
            return

        if tokens[1] == "=":
            # let measureNum = 1 or measureNum = measureNum + 1
            var = tokens[0]
            expr = tokens[2:]
            self.variables[var] = self.evaluate_expression(expr)
            return

        if tokens[0] == "measure":
            # handle 'measure measureNum' or 'measure 1'
            m = self.resolve_value(tokens[1])
            if m not in self.measures:
                self.measures[m] = Measure(m)
            self.current_measure = self.measures[m]
            return

        if tokens[0] == "endmeasure":
            return

        if tokens[1] == ":" or tokens[0].endswith(":"):
            stack_name = tokens[0][:-1] if tokens[0].endswith(":") else tokens[0]
            i = 2 if tokens[1] == ":" else 1
            while i < len(tokens):
                token = tokens[i]

                if token == "volume":
                    i = self._parse_volume_tokens(stack_name, tokens, i + 1)
                else:
                    notes, i = self._resolve_motif_chain(tokens, i)
                    if not notes:
                        break
                    velocity = self.stack_volumes.get(stack_name, 100)
                    if stack_name not in self.current_measure.stacks:
                        self.current_measure.stacks[stack_name] = []
                    self.current_measure.stacks[stack_name].extend([(n, d, velocity) for n, d in notes])

    # ---------------------------------------------------
    # OUTPUT
    # ---------------------------------------------------

    def write_outputs(self, midi_file="song.mid", abc_file="song.abc"):

        # -------- MIDI --------
        mid = MidiFile(ticks_per_beat=TICKS_PER_BEAT)

        for stack_name, stack in self.stacks.items():
            track = MidiTrack()
            mid.tracks.append(track)

            if stack.channel != DRUM_CHANNEL:
                track.append(Message(
                    'program_change',
                    program=GM_INSTRUMENTS.get(stack.instrument, 0),
                    channel=stack.channel,
                    time=0
                ))

            if stack.channel == 0:
                track.append(MetaMessage(
                    'set_tempo',
                    tempo=int(60000000 / self.tempo),
                    time=0
                ))
                # Add time signature meta message
                track.append(MetaMessage(
                    'time_signature',
                    numerator=self.timesig_num,
                    denominator=self.timesig_den,
                    time=0
                ))

            ticks_per_measure = (TICKS_PER_BEAT * 4 * self.timesig_num) // self.timesig_den
            
            # Collect absolute events: (tick, type, pitch, velocity, channel)
            abs_events = []
            
            for m in sorted(self.measures):
                measure_start_tick = (m - 1) * ticks_per_measure
                measure = self.measures[m]
                if stack_name not in measure.stacks:
                    continue

                current_offset = 0
                for note, dur, velocity in measure.stacks[stack_name]:
                    note_list = note if isinstance(note, list) else [note]
                    ticks = duration_to_ticks(dur)

                    for n in note_list:
                        pitch = note_to_midi(n)
                        if pitch is not None:
                            abs_events.append((measure_start_tick + current_offset, 'note_on', pitch, velocity))
                            abs_events.append((measure_start_tick + current_offset + ticks, 'note_off', pitch, 64))
                    
                    current_offset += ticks
            
            # Sort by tick, then note_off before note_on at same tick
            abs_events.sort(key=lambda x: (x[0], 0 if x[1] == 'note_off' else 1))

            last_tick = 0
            for tick, msg_type, pitch, vel in abs_events:
                delta = tick - last_tick
                track.append(Message(
                    msg_type,
                    note=pitch,
                    velocity=vel,
                    time=delta,
                    channel=stack.channel
                ))
                last_tick = tick

        mid.save(midi_file)
        print("Wrote", midi_file)

        # -------- ABC --------
        lines = [
            "X:1",
            "T:Motif Song",
            f"M:{self.timesig_num}/{self.timesig_den}",
            "L:1/4",
            f"Q:{self.tempo}",
            f"K:{self.key}"
        ]

        abc_units_per_measure = float(self.timesig_num) * (4.0 / self.timesig_den)

        for i, (stack_name, stack) in enumerate(self.stacks.items()):
            lines.append(f"V:{i+1} name=\"{stack_name}\"")
            if stack.instrument == "drums":
                lines.append("%%MIDI channel 10") # MIDI channel 10 is 9 zero-indexed
            else:
                lines.append(f"%%MIDI program {GM_INSTRUMENTS.get(stack.instrument, 0)}")

            voice_notes = []
            max_m = max(self.measures.keys()) if self.measures else 0
            for m in range(1, max_m + 1):
                measure = self.measures.get(m)
                m_abc = ""
                total_dur = 0
                
                if measure and stack_name in measure.stacks:
                    notes = measure.stacks[stack_name]
                    for n, d, v in notes:
                        m_abc += f"{note_to_abc(n)}{duration_to_abc(d)} "
                        # sum up durations in ABC units (relative to 1/4)
                        if '/' in d:
                            num, den = d.split('/')
                            total_dur += (float(num) / float(den)) * 4.0
                        else:
                            total_dur += float(d) * 4.0
                
                # Padding
                if total_dur < abc_units_per_measure:
                    diff = abc_units_per_measure - total_dur
                    if diff > 0:
                        # Improved padding for common divisors
                        while diff >= 1.0:
                            m_abc += " z"
                            diff -= 1.0
                        if diff == 0.5: m_abc += " z/2"
                        elif diff > 0: m_abc += f" z{diff}"
                
                voice_notes.append(m_abc.strip())
            
            lines.append(" | ".join(voice_notes) + " |]")

        with open(abc_file, "w") as f:
            f.write("\n".join(lines))

        print("Wrote", abc_file)


# ---------------------------------------------------
# MAIN
# ---------------------------------------------------

def main():
    if len(sys.argv) < 2:
        print("Usage: python motif.py song.mtf")
        return

    interpreter = MotifInterpreter(debug=True)

    with open(sys.argv[1]) as f:
        for line in f:
            interpreter.parse_line(line)

    interpreter.write_outputs()


if __name__ == "__main__":
    main()
