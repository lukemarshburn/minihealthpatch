# Mini Health Panel – The Only Cure+ Patch (Build 42)

Compatibility patch between **Mini Health Panel** (Workshop 2866258937) and
**The Only Cure+ (Field Surgery)** (Workshop 3818733381).

Without it, Mini Health Panel knows nothing about amputations. A stump looks like a healthy limb, the
panel can auto-hide while a stump is going septic, and the right-click menu offers none of TOC+'s actions.
TOC+ only hooks the vanilla health panel, and Mini Health Panel draws its own body and builds its own menu.

## What it does

Amputated limbs are **removed from the body**. The panel draws a clean, pre-rendered body for that
exact set of amputations, with a rounded stump. There are 255 variants per body type, one for every
combination of hand / forearm / upper arm / foot / calf / thigh cuts on each side.

| On the mini panel | Meaning |
|---|---|
| Red line at the stump, darker as it heals | Fresh stump still cicatrizing |
| Orange line | Stump wound is dirty (> 45 %) |
| Blinking stump | Dirty or septic (> 10 %): needs cleaning. The panel will not auto-hide |
| Plain outline | Cicatrized / cauterized stump |
| Drawn prosthesis | The fitted prosthesis replaces the limb, with a leather socket on the stump |

Prostheses follow what is equipped in TOC+:
- **Arm ends:** mechanical hand, hook, knob, knife/bayonet blade, chainsaw.
- **Leg styles:** peg leg (rod and rubber tip) or plated leg (mechanical foot).
- **Material tint:** steel, wood, scrap, medical or cyber.

Right-click menu:
- Stumps are listed as **Amputated – Cicatrization N% – Wound Dirtyness N% – Sepsis N%**. Red text means it needs attention.
- Each body part's submenu gets TOC+'s **Amputate** (with a saw), **Clean Stump** and **Examine Wound**
  options, which run TOC+'s own surgery window and timed actions.
- Muscle-strain overlays are hidden on limbs that no longer exist.

## Install

Enable **Mini Health Panel - The Only Cure+ Patch** (`MiniHealthPanelTOCPlus`) in the mod list, together
with both mods. It is set to load after both.

For local play, copy `Contents/mods/MiniHealthPanelTOCPlus` to `%UserProfile%\Zomboid\mods\`.
To publish on the Workshop, copy this folder (with its `preview.png`) to `%UserProfile%\Zomboid\Workshop\`.

## Files

- `42/media/lua/client/MiniHealthTOCPlus.lua`: the whole patch. It wraps `ISMiniHealth.update`,
  `ISMiniHealth.haveDamagePart`, `ISMiniHealth.getInjuryType` and `MiniHealthTreatment:doBodyPartContextMenu`.
  It reads state through TOC+'s `DataController` and doesn't change either mod's files.
  It also wraps `ISMiniHealth.prerender` / `render` to swap in the amputated body and draw stumps and
  prostheses.
- `42/media/ui/MHPTOC/`: generated textures, for male and female:
  - `body_<abcd>_bg` / `_ol`: the body for each amputation combination.
  - `cap_<k>_<n>`: stump ends.
  - The rest are prosthesis parts.
- `tools/`: the generators (Python 3 with Pillow and numpy). Rerun both if Mini Health Panel changes its body art:

  ```
  python tools/make_prosthesis_textures.py "<MiniHealthPanel>/42/media/ui" Contents/mods/MiniHealthPanelTOCPlus/42/media/ui/MHPTOC
  python tools/make_body_variants.py       "<MiniHealthPanel>/42/media/ui" Contents/mods/MiniHealthPanelTOCPlus/42/media/ui/MHPTOC
  ```

  Add `--check` to `make_body_variants.py` to only compare the regenerated intact body against the panel's art.

## License

The code and tools are under the [MIT License](LICENSE): you can use, modify, fork and redistribute them
freely, as long as you keep the copyright notice (credit to vultrize).

The textures in `42/media/ui/MHPTOC/` are generated from Mini Health Panel's art, so the MIT License
doesn't cover them. Their use is up to Mini Health Panel's author.
