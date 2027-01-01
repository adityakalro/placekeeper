# Everand checkpoints on iPhone and Termux

## Access review · January 1, 2027

Everand's [sign-in guide](https://support.scribd.com/hc/en-us/articles/210135546) supports Google in the browser and iOS app. [Multi-device reading](https://support.scribd.com/hc/en-us/articles/47044532541076) describes synchronization within the same account. These first-party features do not grant Placekeeper delegated access. The [Global Terms of Use](https://support.scribd.com/hc/en-us/articles/210129326) restrict automated access. This review used public documentation only.

| Capability | Supported workflow and limit |
| --- | --- |
| Sign-in and persistence | Use Continue with Google in Everand. Everand owns the session. No documented third-party grant or refresh-token flow found. |
| Saved library, title and author | View them in [Everand](https://support.scribd.com/hc/en-us/articles/210134546). No authorized personal catalog feed found. Pick a matching uploaded EPUB by title, author and edition. |
| Audiobook read and write | Observe playback and seek manually in Everand. No authorized position read or update API found. Enter elapsed media seconds within a section. |
| Ebook read and write | Observe the current section and navigate manually in Everand. No authorized locator read or update API found. Estimate progress within the section. |
| Names, boundaries and timestamps | [Chapter navigation](https://support.scribd.com/hc/en-us/articles/47043813405332) varies by publisher. No authorized TOC or timing feed found. Supply headings and audio durations only when known. |

No private endpoints, browser automation, passwords, cookies, protected downloads or Google tokens are used. For automatic integration, request a documented partner grant from Everand covering these capabilities. Before registering a reader, test read, seek, reread and iPhone confirmation for **each** format on an authorized title, including access expiry and restoring the original positions. Until then Everand is excluded from discovery, Sync now and scheduled writes, including writes to other devices.

## Use

1. In Setup enable **Everand (manual)**. On Sync, find the matching EPUB under **Library uploads** and open **Everand checkpoints**. Use an unencrypted EPUB you have permission to use. ACSM files are ineligible.
2. Choose **Start with EPUB headings** or enter the full ordered list from the matching edition. Verify the list against Everand. Include introductions and credits. For repeated chapter numbers include the parent, e.g. `Story A - Chapter 1`. For audio replace each question mark with that section's duration in whole seconds, e.g. `720 Chapter 1`. Use media time at normal speed. Do not guess missing boundaries.
3. Enter the line number starting at 1 and either elapsed seconds or the percentage **within that section**. At a section boundary use zero in the next section. Confirm access and edition, then save locally. Each format retains its own list and checkpoint.
4. In the destination format, verify its list and choose **Preview here**. The shared SectionMap converts the other saved position through EPUB text offsets. Check the estimated chapter and offset in Everand, move there manually and save the new checkpoint if desired. Preview changes neither checkpoint. No other reader receives these values.
5. Coverage counts matched sections and the fraction of mapped EPUB text. Heading alignment cannot verify identical prose. Check unmatched labels, order and edition if a mapping fails. Missing sections and gaps can prevent a handoff. If a title disappears or access expires, restore access in Everand before confirming. Placekeeper cannot detect that remotely.

Data lives in the private data directory under `library/<upload-id>/everand.json`. Disabling the plugin retains it. Clear either checkpoint in the panel or delete the upload to remove both. Anyone with access to this installation's private UI can view enabled checkpoints. Keep it on a trusted network.

## Termux release check

The existing [Termux service](termux.md) needs no additional packages. Test the branch in a clean checkout using the installed Python environment. Run `.venv/bin/python -m unittest discover -s tests` and exercise the two manual directions on a test edition. Before switching an existing installation at `~/placekeeper`, check for local changes and back up private data. Follow the [upgrade guide](upgrading.md) for the release once merged. Recheck service health, existing readers and both checkpoints after restart. No live account or device verification is implied by synthetic tests.
