## How light Rakiza Core is

| Moment | Memory (Task Manager) | Private memory | Threads | Handles | CPU |
|---|---|---|---|---|---|
| Waiting in the tray (3 minutes) | **7.9 MB** | 40.8 MB | 2 | 372 | 0.22 % of one core |
| Window open: Home | **117 MB** | 82.6 MB | 12 | 776 | 3.75 % of one core |
| Window open: Converter | **117.5 MB** | 82.7 MB | 12 | 778 |  |
| Window open: Uninstaller (list loaded) | **130.6 MB** | 86.1 MB | 15 | 843 | 0.16 % of one core |
| Window open: History | **131 MB** | 86.1 MB | 15 | 843 |  |
| Window open: Look (wheel previews) | **131.3 MB** | 86.1 MB | 15 | 843 |  |
| Window open: PDF | **131.4 MB** | 86.7 MB | 15 | 843 |  |
| Window open: Organizer | **135.6 MB** | 91.3 MB | 12 | 843 |  |
| Window open: Startup | **140.5 MB** | 93.6 MB | 13 | 850 |  |
| Window open: Scan | **141.7 MB** | 94.7 MB | 13 | 850 |  |
| Window open: Changes | **143.2 MB** | 96.1 MB | 13 | 851 |  |
| Window just closed | **140.8 MB** | 96.7 MB | 13 | 853 | 0 % of one core |
| Window closed for 2 minutes (freed) | **6 MB** | 86 MB | 6 | 831 | 0.16 % of one core |
| Quick menu open | **6 MB** | 86 MB | 6 | 831 |  |
| Quick menu just closed | **6 MB** | 86 MB | 6 | 831 |  |
| Quick menu closed for 2 minutes | **16.3 MB** | 86.1 MB | 8 | 833 | 0.1 % of one core |
| Just converted a 12 MP photo to WebP | **309 MB** | 357.9 MB | 12 | 848 |  |
| Six seconds after converting | **2.4 MB** | 89.5 MB | 12 | 845 |  |
| A minute after converting | **6.2 MB** | 89.5 MB | 6 | 840 |  |
| Just removed a background (AI model loaded) | **33 MB** | 91 MB | 7 | 847 |  |
| A minute after removing a background | **9.1 MB** | 90.9 MB | 5 | 839 |  |
| Just took the sound out of a 1080p video | **26.6 MB** | 90.9 MB | 6 | 842 |  |
| Just made a GIF from it | **27.5 MB** | 90.9 MB | 6 | 850 |  |
| A minute after the video jobs | **6.1 MB** | 90.9 MB | 5 | 839 |  |
| After 10 rounds of open, Uninstaller, close, convert | **2.6 MB** | 98.5 MB | 10 | 857 |  |
| Two minutes later (window freed, memory tidied) | **6.4 MB** | 90 MB | 7 | 841 | 0.05 % of one core |
| Window open again: Home | **68 MB** | 96.9 MB | 12 | 864 |  |
| Window open behind another program (2 minutes) | **9.6 MB** | 96.5 MB | 4 | 839 | 0.23 % of one core |
| Space map of Program Files shown (99 s) | **119.4 MB** | 147.8 MB | 11 | 870 |  |
| Space left for 5 minutes (map let go) | **2.5 MB** | 143.7 MB | 4 | 848 | 0.39 % of one core |
| Window closed for 2 minutes after Space | **10.6 MB** | 130.8 MB | 7 | 849 | 0.16 % of one core |
| Changes' look, first time (a small copy that reads and quits) | **38.2 MB** at most | | | | took 0.9 s |
| Changes' look, second time (a small copy that reads and quits) | **37.9 MB** at most | | | | took 0.9 s |

- Started (log file opened) after **0.36 s**
- Most memory used at any moment: 356.2 MB
- Processes still running under Rakiza Core at the end: 0
- App folder: 354 MB
- Machine: GitHub windows-latest, 4 cores

## The built app, end to end

- ok: Changes' look (first) finished by itself in 0.9 s (exit code 0)
- ok: Changes' look (second) finished by itself in 0.9 s (exit code 0)
- ok: Changes' look wrote down what it found
- ok: Changes' look could read everything ()
- ok: no copy of Changes' look is left running (0)
- ok: Microsoft Defender finds nothing in the built app's files (exit code 0)
- ok: archives can be opened with Rakiza Core (Open with: "D:\a\corefold\corefold\dist\RakizaCore\RakizaCore.exe" --browse "%1")
- ok: Rakiza Core is listed under Open with for .zip
- ok: a double-clicked archive opens in Rakiza Core (while it runs)
- ok: the background remover ran in its helper
- ok: no background remover helper is left running (0)
- ok: the build has Qt's player (FFmpeg plugin) for Quick look

## Last checks

- ok: a double-clicked archive opens Rakiza Core when it wasn't running
- ok: uninstalling takes Rakiza Core out of Open with
- ok: …for .zip too
- ok: …and the right-click menu
