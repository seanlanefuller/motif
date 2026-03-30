# Motif Music DSL

Motif is a Domain-Specific Language (DSL) designed for algorithmic music composition. It allows you to define musical patterns (motifs), apply transformations, and arrange them into measures to generate both MIDI files and ABC notation.

## Philosophy

Motif is designed around three principles:

1. Structure over improvisation
2. Deterministic musical architecture
3. Transform-based composition

Instead of recording notes linearly, Motif encourages you to define musical ideas
and transform them across space (measures), pitch, and rhythm.

## Getting Started

### Prerequisites
- Python 3.12+
- `mido` library (install via `pip install mido`)

### Execution
Run the interpreter on a `.mtf` file:
```bash
python3 motif.py song.mtf
```
This will produce:
- `song.mid`: Standard MIDI file.
- `song.abc`: ABC notation file (viewable with ABC editors).

---

## Language Specification

### 1. Global Settings
At the top of your `.mtf` file, define the global parameters:
- `tempo <bpm>`: (e.g., `tempo 120`)
- `timesig <num>/<den>`: (e.g., `timesig 4/4`)
- `key <key_name>`: (e.g., `key C`)

### 2. Stacks (Instrument Tracks)
Define your instrument tracks using the `stack` keyword:
```mtf
stack melody vibraphone
stack bass acoustic_bass
stack drums drums
```
Motif supports all 128 General MIDI instruments by name (e.g., `tenor_sax`, `marimba`, `drawbar_organ`). See `gm_instruments.py` for the full list.

### 3. Variables and Motifs
Define reusable patterns or numeric values using `let`:
- **Numbers**: `let measureNum = 1`
- **Motifs**: A list of `note duration` pairs inside brackets.
```mtf
let motif1 = [C4 1/4 E4 1/4 G4 1/4 A4 1/4]
let riff = [C4 1/8 G3 1/8]
```

**Notes**: Standard pitch notation (e.g., `C4`, `F#3`, `Bb2`). If the octave is omitted (e.g., `C`, `G`), it defaults to **Octave 4**. Use `rest` or `z` for musical rests.

**Chords**: Define chords using the syntax `root.quality.inversion`.
- **Qualities**: `maj` (major), `min` (minor), `dim` (diminished), `aug` (augmented).
- **Inversions**: `0` (root), `1` (first), `2` (second).
Example: `C4.maj.0`, `A3.min.1`.

**Durations**: Fractional (e.g., `1/4`, `1/2`, `1/8`, `1/16`) or whole numbers (e.g., `1`).

### 4. Measures
Music is organized into measures. The interpreter uses absolute measure numbers to ensure everything stays aligned.
```mtf
measure 1
    melody: motif1
    bass: [C2 1/1]
endmeasure
```
If a measure is skipped for a stack, the interpreter automatically fills it with rests in the ABC output and anchors the next note to the correct MIDI tick.

### 5. Assignments and Transformations
Add a motif to a stack within a measure using the `<stack_name>: <motif>` syntax. You can chain transformations:
- `up <semitones>`: Transpose up.
- `down <semitones>`: Transpose down.
- `multiply <factor>`: Scale durations.
- `backwards`: Reverse the sequence of notes in the motif.
- `mutate <percent>`: Randomly mutate each note's pitch or duration.

**Generative Commands**:
- `seed <integer>`: Set the random seed for reproducible results.
- `choose(arg1, arg2, ...)`: Choose one of the arguments.
  Arguments can be weighted: `choose(0.7 motifA, 0.3 motifB)`.
  Arguments can be motifs, variables, or motifs with transforms.

**Volume Control**: Change the volume (velocity) of a stack.
```mtf
melody: volume forte
bass: volume 60
```
- **Text dynamics**: `ppp`, `pp`, `p`, `mp`, `mf`, `f`, `ff`, `fff`, `piano`, `forte`.
- **Numeric**: `1` (quiet) to `100` (loud).

**Inline Motifs**: You can define motifs directly on a stack line.
```mtf
melody: [A4 1/2 G4 1/2] up 2
```

### 6. Control Flow
Use `for` loops to repeat sections or apply dynamic transformations:
```mtf
for i in 1..4
    measure measureNum
        melody: motif1 up i
    endmeasure
    let measureNum = measureNum + 1
endfor
```

---

## Example
```mtf
tempo 140
timesig 4/4
key C

stack piano piano
let chord_c = [C4 1/4 E4 1/4 G4 1/4 C5 1/4]

measure 1
    piano: chord_c
endmeasure

measure 2
    piano: chord_c up 2
endmeasure
```
