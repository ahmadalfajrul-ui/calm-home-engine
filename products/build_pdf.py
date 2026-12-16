#!/usr/bin/env python3
"""
Programmatic Print-Ready Digital Product Suite Builder for Calm Hearth Studio.
Generates both US Letter (8.5x11in) and A4 (210x297mm) PDFs + crisp PNG listing mockups.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from PIL import Image, ImageDraw
import weasyprint
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
PRODUCTS_DIR = REPO_ROOT / "products"
DIST_DIR = PRODUCTS_DIR / "dist"
PREVIEWS_DIR = REPO_ROOT / "site" / "assets" / "previews"
CSS_TEMPLATE = (PRODUCTS_DIR / "templates" / "base_styles.css").read_text(encoding="utf-8")

PAPER_SIZES = {
    "US-Letter": ("8.5in 11in", "11in"),
    "A4": ("210mm 297mm", "297mm"),
}


def _css_for(size_key: str) -> str:
    page_size, cover_h = PAPER_SIZES[size_key]
    return (
        CSS_TEMPLATE.replace("PAGE_SIZE_PLACEHOLDER", page_size)
        .replace("COVER_HEIGHT_PLACEHOLDER", cover_h)
    )


def _wrap_html(title: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{title}</title>
</head>
<body>
{body_html}
</body>
</html>"""


def build_lead_magnet_html(brand_name: str) -> str:
    days_circles = "".join(f'<div class="habit-day">{d}</div>' for d in range(1, 31))
    notes_lines = "".join('<div class="write-line"></div>' for _ in range(5))
    body = f"""
<section class="cover">
  <div class="cover-frame">
    <div>
      <div class="kicker">{brand_name} · Free Printable Guide</div>
      <div class="sage-rule"></div>
    </div>
    <div>
      <h1 class="cover-title">The 15-Minute Evening Home Reset</h1>
      <p class="cover-sub">A gentle, five-zone nightly rhythm to clear visual clutter, quiet your mind, and wake up to a peaceful home every single morning.</p>
      <div class="cover-pills">
        <span class="pill">5 Simple Zones</span>
        <span class="pill">15 Minutes Total</span>
        <span class="pill">30-Day Habit Tracker</span>
      </div>
    </div>
    <div class="cover-footer">Print on US Letter or A4 · Laminate or Clip Inside Pantry Door</div>
  </div>
</section>

<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">Nightly Minimalist Routine</div>
      <h1>Your 15-Minute Five-Zone Reset</h1>
    </div>
    <div class="page-tag">No Perfection Required</div>
  </div>
  <p class="lead">Set a quiet 15-minute timer after dinner. Move gently from zone to zone—stopping as soon as the timer finishes. Consistency beats deep-cleaning burnout.</p>

  <div class="grid-2">
    <div class="card">
      <h2>1. Kitchen Counter &amp; Sink (5 Min)</h2>
      <ul class="checklist">
        <li><span class="box"></span><span>Load dishes or wash remaining cups so the sink rests empty</span></li>
        <li><span class="box"></span><span>Wipe kitchen counters and stove with warm soapy cloth</span></li>
        <li><span class="box"></span><span>Return spices, oils, and jars to their calm home</span></li>
        <li><span class="box"></span><span>Hang a fresh dry kitchen towel for tomorrow morning</span></li>
      </ul>
    </div>
    <div class="card">
      <h2>2. Living Area Reset (3 Min)</h2>
      <ul class="checklist">
        <li><span class="box"></span><span>Fold throw blankets and gently fluff cushions</span></li>
        <li><span class="box"></span><span>Clear mugs, books, and stray toys back to baskets</span></li>
        <li><span class="box"></span><span>Align remotes and coasters neatly on a tray</span></li>
        <li><span class="box"></span><span>Dim overhead lights to signal calm evening rest</span></li>
      </ul>
    </div>
  </div>

  <div class="grid-2">
    <div class="card">
      <h2>3. Entryway &amp; Shoes (2 Min)</h2>
      <ul class="checklist">
        <li><span class="box"></span><span>Line up shoes neatly on the mat or rack</span></li>
        <li><span class="box"></span><span>Place keys, bags, and outerwear in one designated spot</span></li>
        <li><span class="box"></span><span>Recycle junk mail immediately before it stacks up</span></li>
      </ul>
    </div>
    <div class="card">
      <h2>4. Flat Surfaces &amp; Tomorrow (5 Min)</h2>
      <ul class="checklist">
        <li><span class="box"></span><span>Clear dining table and workspace desk completely</span></li>
        <li><span class="box"></span><span>Plug in devices at a single calm charging station</span></li>
        <li><span class="box"></span><span>Lay out tomorrow's essentials and morning kettle/mug</span></li>
      </ul>
    </div>
  </div>

  <div class="card-sage">
    <h3>30-Day Calm Evening Tracker</h3>
    <p class="lead" style="margin-bottom:6pt;">Shade one circle each evening you complete even half of your reset.</p>
    <div class="habit-grid">{days_circles}</div>
  </div>
</section>
"""
    return _wrap_html("The 15-Minute Evening Home Reset", body)


def build_flagship_system_html(brand_name: str) -> str:
    declutter_1_15 = [
        ("Day 01", "Entryway Shoes & Coat Hooks", "Keep only daily-wear shoes; donate unworn pairs."),
        ("Day 02", "Kitchen Junk Drawer", "Empty fully, wipe liner, keep only working essentials."),
        ("Day 03", "Pantry Dry Goods Shelf", "Check dates, group grains/snacks in clear jars or bins."),
        ("Day 04", "Refrigerator Door & Condiments", "Discard expired sauces; wipe glass shelves clean."),
        ("Day 05", "Under the Kitchen Sink", "Keep 3 core cleaners; remove half-empty duplicates."),
        ("Day 06", "Mugs, Tumblers & Water Bottles", "Keep your favorite daily set; release chipped cups."),
        ("Day 07", "Food Storage Containers", "Match every container with a lid; recycle orphans."),
        ("Day 08", "Living Room Coffee Table & Tray", "Clear completely; return only 2–3 calm essentials."),
        ("Day 09", "Bookshelf & Magazines", "Keep books you re-read or love; donate the rest."),
        ("Day 10", "Cables, Chargers & Old Tech", "Label working cords; responsibly recycle broken ones."),
        ("Day 11", "Bathroom Countertop", "Clear down to daily wash, towel, and toothbrush."),
        ("Day 12", "Medicine & First-Aid Box", "Safely dispose of expired items; restock basics."),
        ("Day 13", "Towels & Linen Closet", "Keep 2 sets per person/bed; donate frayed linens."),
        ("Day 14", "Nightstand Surface & Drawer", "Keep only lamp, water, book, and quiet essentials."),
        ("Day 15", "Halfway Pause & Donation Drop-Off", "Deliver your donation box immediately out of the home."),
    ]
    declutter_16_30 = [
        ("Day 16", "Everyday Tops & Shirts", "Keep garments that fit well and feel comfortable today."),
        ("Day 17", "Bottoms, Dresses & Outerwear", "Release anything needing repairs you have avoided."),
        ("Day 18", "Socks, Scarves & Accessories", "Match pairs; fold neatly in drawer dividers."),
        ("Day 19", "Handbags, Backpacks & Totes", "Empty pockets; keep 2–3 versatile daily bags."),
        ("Day 20", "Workspace Desk & Stationery", "Test every pen; keep one neat cup of working tools."),
        ("Day 21", "Paperwork & Mail Stack", "File vital records; shred outdated receipts and flyers."),
        ("Day 22", "Digital Desktop & Phone Home", "Delete unused apps; organize files into 4 clean folders."),
        ("Day 23", "Laundry Area & Supplies", "Consolidate detergents; clear lint and lost socks."),
        ("Day 24", "Utility / Broom Closet", "Hang tools cleanly; discard broken hangers or brushes."),
        ("Day 25", "Guest Space / Spare Corner", "Remove stored clutter so the room feels welcoming."),
        ("Day 26", "Hobby & Craft Supplies", "Keep active projects; gift unused kits to someone else."),
        ("Day 27", "Car Interior & Glovebox", "Empty trash, wipe dash, keep emergency kit tidy."),
        ("Day 28", "Sentimental Keepsake Box", "Choose one dedicated linen box for treasured memories."),
        ("Day 29", "Whole-Home 15-Minute Walk-Through", "Gather any lingering stray items into your final box."),
        ("Day 30", "Final Donation Drop & Calm Celebration", "Enjoy quiet tea in your lighter, calmer home."),
    ]

    def _rows(items: list[tuple[str, str, str]]) -> str:
        return "".join(
            f'<tr><td style="width:12%;font-weight:700;color:#4E614B;"><span class="box" style="margin-right:6pt;vertical-align:middle;"></span>{d}</td>'
            f'<td style="width:32%;font-weight:600;">{zone}</td>'
            f'<td>{task}</td></tr>'
            for d, zone, task in items
        )

    blank_inventory = "".join(
        '<tr class="blank-row"><td></td><td></td><td></td><td></td><td style="text-align:center;"><span class="box"></span></td></tr>'
        for _ in range(14)
    )
    blank_budget = "".join(
        '<tr class="blank-row"><td></td><td></td><td></td><td></td></tr>'
        for _ in range(10)
    )
    nospend_circles = "".join(f'<div class="habit-day">{d}</div>' for d in range(1, 31))
    notes_lines_10 = "".join('<div class="write-line"></div>' for _ in range(10))

    body = f"""
<!-- PAGE 1: COVER -->
<section class="cover">
  <div class="cover-frame">
    <div>
      <div class="kicker">{brand_name} · Complete Printable Edition</div>
      <div class="sage-rule"></div>
    </div>
    <div>
      <h1 class="cover-title">The Calm Minimalist Home System</h1>
      <p class="cover-sub">A peaceful, step-by-step printable toolkit for decluttering room by room, simplifying cleaning rhythms, organizing your pantry, and living intentionally with less.</p>
      <div class="cover-pills">
        <span class="pill">30-Day Declutter</span>
        <span class="pill">Cleaning Rhythm</span>
        <span class="pill">Pantry &amp; Meals</span>
        <span class="pill">Capsule Wardrobe</span>
        <span class="pill">Mindful Budget</span>
      </div>
    </div>
    <div class="cover-footer">Includes US Letter &amp; A4 Print-Ready Editions · Personal Use License</div>
  </div>
</section>

<!-- PAGE 2: PHILOSOPHY & QUICK START -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">01 · Welcome &amp; Quick Start</div>
      <h1>Four Pillars of a Calm Home</h1>
    </div>
    <div class="page-tag">Start Small</div>
  </div>
  <div class="quote-box">
    "Simplicity is not about having an empty house; it is about making room for peace, gratitude, and the people who matter most."
  </div>
  <div class="grid-2">
    <div class="card">
      <h2>1. Clear Before You Organize</h2>
      <p>Never buy storage bins until you have decluttered first. Organizing clutter only hides stress in prettier boxes.</p>
    </div>
    <div class="card">
      <h2>2. Fifteen Minutes Beats Perfection</h2>
      <p>Every roadmap task in this binder is sized for 15–20 calm minutes so you build lasting momentum without exhaustion.</p>
    </div>
  </div>
  <div class="grid-2">
    <div class="card">
      <h2>3. One Home for Every Item</h2>
      <p>When every daily essential has an obvious, easy-to-reach home, evening resets take minutes instead of hours.</p>
    </div>
    <div class="card">
      <h2>4. Mindful, Debt-Free Inflow</h2>
      <p>Protect your peace at the front door. Buy thoughtfully, stay debt-free, and honor the one-in, one-out rhythm.</p>
    </div>
  </div>
  <div class="card-sage">
    <h3>How to Use This Printable System</h3>
    <ul class="checklist">
      <li><span class="box"></span><span>Print the full binder or only the weekly sheets you need right now</span></li>
      <li><span class="box"></span><span>Keep the 30-Day Declutter Roadmap on a clipboard in your kitchen or entryway</span></li>
      <li><span class="box"></span><span>Place the Weekly Cleaning Rhythm and Pantry Inventory inside a pantry cabinet door</span></li>
      <li><span class="box"></span><span>Review your Mindful Budget &amp; Gratitude Notes once every Sunday evening</span></li>
    </ul>
  </div>
</section>

<!-- PAGE 3: 30-DAY DECLUTTER DAYS 1-15 -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">02 · 30-Day Declutter Roadmap (Part 1)</div>
      <h1>Days 01 – 15: High-Traffic Calm</h1>
    </div>
    <div class="page-tag">15 Min / Day</div>
  </div>
  <p class="lead">Begin in the spaces you touch first every morning. Check off each day as you finish and place donations straight into one box near the door.</p>
  <table class="planner">
    <thead><tr><th>Day</th><th>Focus Zone</th><th>15-Minute Calm Action</th></tr></thead>
    <tbody>{_rows(declutter_1_15)}</tbody>
  </table>
</section>

<!-- PAGE 4: 30-DAY DECLUTTER DAYS 16-30 -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">03 · 30-Day Declutter Roadmap (Part 2)</div>
      <h1>Days 16 – 30: Wardrobes, Paper &amp; Peace</h1>
    </div>
    <div class="page-tag">15 Min / Day</div>
  </div>
  <p class="lead">In the second half of the month, lighten your wardrobe, workspace, and hidden closets so every cabinet opens smoothly.</p>
  <table class="planner">
    <thead><tr><th>Day</th><th>Focus Zone</th><th>15-Minute Calm Action</th></tr></thead>
    <tbody>{_rows(declutter_16_30)}</tbody>
  </table>
</section>

<!-- PAGE 5: 4-BOX DECISION SHEET -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">04 · Mindful Sorting Guide</div>
      <h1>The Four-Box Declutter Method</h1>
    </div>
    <div class="page-tag">Zero Decision Fatigue</div>
  </div>
  <p class="lead">Before touching any drawer or shelf, set down four labeled bags or boxes so every item gets an immediate decision.</p>
  <div class="grid-2">
    <div class="card">
      <h2>Box 1 · Keep (With Purpose)</h2>
      <p>Items you actively use, genuinely enjoy, and have space to store neatly without crowding.</p>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
    </div>
    <div class="card">
      <h2>Box 2 · Donate (Pass On Benefit)</h2>
      <p>Clean, working items you no longer need that can bring immediate usefulness to another household.</p>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
    </div>
  </div>
  <div class="grid-2">
    <div class="card">
      <h2>Box 3 · Relocate (Wrong Room)</h2>
      <p>Useful items that wandered away from their true home. Return these at the end of your 15 minutes.</p>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
    </div>
    <div class="card">
      <h2>Box 4 · Discard / Recycle</h2>
      <p>Broken, expired, stained, or unusable items. Release without guilt and dispose responsibly.</p>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
    </div>
  </div>
  <div class="card-sage">
    <h3>Three Calm Questions When You Feel Stuck</h3>
    <ul class="checklist">
      <li><span class="box"></span><span>Have I used this item in the past 12 months—or would I buy it again today?</span></li>
      <li><span class="box"></span><span>Does keeping this cost me more visual peace and cleaning time than the value it adds?</span></li>
      <li><span class="box"></span><span>Could someone else benefit from this item right now instead of letting it sit idle?</span></li>
    </ul>
  </div>
</section>

<!-- PAGE 6: WEEKLY CLEANING RHYTHM -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">05 · Sustainable Home Care</div>
      <h1>Weekly Minimalist Cleaning Rhythm</h1>
    </div>
    <div class="page-tag">Light &amp; Repeatable</div>
  </div>
  <div class="card-sage">
    <h3>Daily 15-Minute Anchor Habits (Mon – Sun)</h3>
    <div class="grid-2" style="margin-bottom:0;">
      <ul class="checklist">
        <li><span class="box"></span><span>Make beds &amp; open curtains for morning light</span></li>
        <li><span class="box"></span><span>One load of laundry (wash, dry, fold, put away)</span></li>
      </ul>
      <ul class="checklist">
        <li><span class="box"></span><span>Wipe kitchen counters &amp; clear sink at night</span></li>
        <li><span class="box"></span><span>5-minute living room &amp; entryway tidy</span></li>
      </ul>
    </div>
  </div>
  <table class="planner">
    <thead><tr><th style="width:18%;">Day</th><th style="width:26%;">Focus Area</th><th>Calm 20-Minute Tasks</th></tr></thead>
    <tbody>
      <tr><td><strong>Monday</strong></td><td>Kitchen &amp; Pantry</td><td><span class="box" style="margin-right:6pt;"></span>Wipe cabinet fronts, microwave, fridge handles &amp; mop kitchen floor</td></tr>
      <tr><td><strong>Tuesday</strong></td><td>Bathrooms</td><td><span class="box" style="margin-right:6pt;"></span>Clean mirrors, sinks, toilets, showers &amp; swap hand towels</td></tr>
      <tr><td><strong>Wednesday</strong></td><td>Dust &amp; Surfaces</td><td><span class="box" style="margin-right:6pt;"></span>Dust shelves, windowsills, light switches &amp; workspace desk</td></tr>
      <tr><td><strong>Thursday</strong></td><td>Floors &amp; Rugs</td><td><span class="box" style="margin-right:6pt;"></span>Vacuum high-traffic zones, shake entryway mat &amp; damp mop</td></tr>
      <tr><td><strong>Friday</strong></td><td>Bedrooms &amp; Linens</td><td><span class="box" style="margin-right:6pt;"></span>Wash bed sheets, clear nightstands &amp; tidy closet floor</td></tr>
      <tr><td><strong>Saturday</strong></td><td>Pantry &amp; Reset</td><td><span class="box" style="margin-right:6pt;"></span>Check pantry inventory, plan meals &amp; take out recycling</td></tr>
      <tr><td><strong>Sunday</strong></td><td>Rest &amp; Gratitude</td><td><span class="box" style="margin-right:6pt;"></span>No heavy chores—only gentle 15-minute evening reset</td></tr>
    </tbody>
  </table>
</section>

<!-- PAGE 7: MONTHLY & SEASONAL DEEP RESET -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">06 · Long-Term Home Stewardship</div>
      <h1>Monthly &amp; Seasonal Deep Reset</h1>
    </div>
    <div class="page-tag">Calm Maintenance</div>
  </div>
  <div class="card">
    <h2>Monthly 45-Minute Maintenance</h2>
    <ul class="checklist">
      <li><span class="box"></span><span>Descale electric kettle / coffee maker and run dishwasher cleaning cycle</span></li>
      <li><span class="box"></span><span>Wipe washing machine gasket, clean dryer lint trap deeply, check vacuum filter</span></li>
      <li><span class="box"></span><span>Sanitize trash cans, doorknobs, cabinet pulls, and light switches</span></li>
      <li><span class="box"></span><span>Audit refrigerator &amp; freezer; eat through older pantry staples first</span></li>
    </ul>
  </div>
  <div class="grid-2">
    <div class="card">
      <h2>Spring &amp; Summer Reset</h2>
      <ul class="checklist">
        <li><span class="box"></span><span>Wash windows, screens, and curtains</span></li>
        <li><span class="box"></span><span>Rotate mattresses &amp; air out pillows</span></li>
        <li><span class="box"></span><span>Switch to light breathable linens</span></li>
        <li><span class="box"></span><span>Clean ceiling fans &amp; AC filters</span></li>
      </ul>
    </div>
    <div class="card">
      <h2>Autumn &amp; Winter Reset</h2>
      <ul class="checklist">
        <li><span class="box"></span><span>Deep-clean oven &amp; range hood filter</span></li>
        <li><span class="box"></span><span>Check smoke detector batteries</span></li>
        <li><span class="box"></span><span>Prepare cozy blankets &amp; entryway mat</span></li>
        <li><span class="box"></span><span>Donate outgrown coats before winter</span></li>
      </ul>
    </div>
  </div>
</section>

<!-- PAGE 8: PANTRY & FRIDGE INVENTORY -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">07 · Zero-Waste Kitchen</div>
      <h1>Pantry &amp; Fridge Inventory</h1>
    </div>
    <div class="page-tag">Shop Your Shelves First</div>
  </div>
  <p class="lead">Track staples before grocery shopping to avoid duplicate purchases, reduce food waste, and keep every shelf airy and easy to scan.</p>
  <table class="planner">
    <thead>
      <tr>
        <th style="width:34%;">Item Name</th>
        <th style="width:20%;">Zone (Pantry/Fridge)</th>
        <th style="width:14%;">Qty</th>
        <th style="width:18%;">Use By</th>
        <th style="width:14%;text-align:center;">Restock</th>
      </tr>
    </thead>
    <tbody>{blank_inventory}</tbody>
  </table>
</section>

<!-- PAGE 9: WEEKLY MEAL & GROCERY PLANNER -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">08 · Simple Nourishment</div>
      <h1>Minimalist Meal &amp; Grocery Planner</h1>
    </div>
    <div class="page-tag">Week Of: ____________</div>
  </div>
  <div class="grid-2">
    <div class="card">
      <h2>Weekly Meal Rhythm</h2>
      <table class="planner" style="margin-bottom:0;">
        <thead><tr><th style="width:26%;">Day</th><th>Simple Nourishing Meal</th></tr></thead>
        <tbody>
          <tr class="blank-row"><td><strong>Mon</strong></td><td></td></tr>
          <tr class="blank-row"><td><strong>Tue</strong></td><td></td></tr>
          <tr class="blank-row"><td><strong>Wed</strong></td><td></td></tr>
          <tr class="blank-row"><td><strong>Thu</strong></td><td></td></tr>
          <tr class="blank-row"><td><strong>Fri</strong></td><td></td></tr>
          <tr class="blank-row"><td><strong>Sat</strong></td><td></td></tr>
          <tr class="blank-row"><td><strong>Sun</strong></td><td></td></tr>
        </tbody>
      </table>
    </div>
    <div class="card">
      <h2>Categorized Grocery List</h2>
      <h3>Fresh Produce</h3>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
      <h3 style="margin-top:10pt;">Proteins &amp; Dairy</h3>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
      <h3 style="margin-top:10pt;">Pantry &amp; Household</h3>
      <div class="lines"><div class="write-line"></div><div class="write-line"></div><div class="write-line"></div></div>
    </div>
  </div>
</section>

<!-- PAGE 10: CAPSULE WARDROBE PLANNER -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">09 · Effortless Mornings</div>
      <h1>Seasonal Capsule Wardrobe Planner</h1>
    </div>
    <div class="page-tag">Season: ____________</div>
  </div>
  <p class="lead">Curate a cohesive, comfortable neutral palette (3 base neutrals + 2 soft accent tones) so getting dressed takes under two minutes.</p>
  <div class="grid-2">
    <div class="card">
      <h2>Core Tops &amp; Layers (10–12)</h2>
      <div class="lines">{"".join('<div class="write-line"></div>' for _ in range(7))}</div>
    </div>
    <div class="card">
      <h2>Bottoms &amp; Dresses (6–8)</h2>
      <div class="lines">{"".join('<div class="write-line"></div>' for _ in range(7))}</div>
    </div>
  </div>
  <div class="grid-2">
    <div class="card">
      <h2>Outerwear &amp; Scarves (4–6)</h2>
      <div class="lines">{"".join('<div class="write-line"></div>' for _ in range(5))}</div>
    </div>
    <div class="card">
      <h2>Shoes &amp; Everyday Bags (4–5)</h2>
      <div class="lines">{"".join('<div class="write-line"></div>' for _ in range(5))}</div>
    </div>
  </div>
</section>

<!-- PAGE 11: MINDFUL HOUSEHOLD BUDGET & NO-SPEND -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">10 · Debt-Free Financial Calm</div>
      <h1>Mindful Budget &amp; No-Spend Tracker</h1>
    </div>
    <div class="page-tag">Month: ____________</div>
  </div>
  <p class="lead">Align household spending with your true priorities: necessities first, generous charity/savings second, and calm zero-debt living.</p>
  <table class="planner">
    <thead>
      <tr>
        <th style="width:36%;">Household Category</th>
        <th style="width:20%;">Planned</th>
        <th style="width:20%;">Actual</th>
        <th style="width:24%;">Difference / Notes</th>
      </tr>
    </thead>
    <tbody>
      <tr><td>Housing &amp; Utilities</td><td></td><td></td><td></td></tr>
      <tr><td>Groceries &amp; Household Basics</td><td></td><td></td><td></td></tr>
      <tr><td>Charity, Giving &amp; Family Support</td><td></td><td></td><td></td></tr>
      <tr><td>Emergency Savings &amp; Future Goals</td><td></td><td></td><td></td></tr>
      {blank_budget}
    </tbody>
  </table>
  <div class="card-sage">
    <h3>30-Day Mindful No-Spend Challenge (Non-Essentials)</h3>
    <div class="habit-grid">{nospend_circles}</div>
  </div>
</section>

<!-- PAGE 12: NOTES & GRATITUDE -->
<section class="page-break">
  <div class="page-header">
    <div>
      <div class="page-tag">11 · Intentional Reflection</div>
      <h1>Calm Home Goals &amp; Gratitude Notes</h1>
    </div>
    <div class="page-tag">{brand_name}</div>
  </div>
  <div class="card-sage">
    <h3>This Month's Top Three Home Intentions</h3>
    <ul class="checklist">
      <li><span class="box"></span><span style="width:100%;border-bottom:0.6pt solid #B8C4B4;height:14pt;"></span></li>
      <li><span class="box"></span><span style="width:100%;border-bottom:0.6pt solid #B8C4B4;height:14pt;"></span></li>
      <li><span class="box"></span><span style="width:100%;border-bottom:0.6pt solid #B8C4B4;height:14pt;"></span></li>
    </ul>
  </div>
  <div class="card">
    <h2>Journal, Ideas &amp; Gratitude</h2>
    <div class="lines">{notes_lines_10}</div>
  </div>
  <p style="font-size:8pt;color:#8A847A;text-align:center;margin-top:16pt;">
    © {brand_name} · Created for personal household use. Thank you for supporting calm, mindful living.
  </p>
</section>
"""
    return _wrap_html("The Calm Minimalist Home System", body)


def render_pdf(html_str: str, size_key: str, out_pdf: Path) -> Path:
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    css = weasyprint.CSS(string=_css_for(size_key))
    weasyprint.HTML(string=html_str).write_pdf(str(out_pdf), stylesheets=[css])
    return out_pdf


def build_mockup_preview(pdf_path: Path, output_png: Path, pages: list[int]) -> Path:
    """Render selected PDF pages via pdftoppm and compose a clean studio mockup PNG."""
    tmp_dir = pdf_path.parent / "_tmp_pages"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    rendered_imgs: list[Image.Image] = []
    for p in pages:
        prefix = tmp_dir / f"{pdf_path.stem}_p{p}"
        subprocess.run(
            ["pdftoppm", "-png", "-r", "150", "-f", str(p), "-l", str(p), str(pdf_path), str(prefix)],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        matches = sorted(tmp_dir.glob(f"{pdf_path.stem}_p{p}*.png"))
        if matches:
            rendered_imgs.append(Image.open(matches[0]).convert("RGB"))

    canvas_w, canvas_h = 1600, 1080
    canvas = Image.new("RGB", (canvas_w, canvas_h), (239, 233, 221))
    draw = ImageDraw.Draw(canvas)

    # Subtle sage border accent
    draw.rectangle([24, 24, canvas_w - 24, canvas_h - 24], outline=(212, 203, 187), width=2)

    count = len(rendered_imgs)
    gap = 44
    margin_x = 90
    card_w = (canvas_w - margin_x * 2 - gap * (count - 1)) // max(1, count)
    max_h = canvas_h - 150

    for idx, im in enumerate(rendered_imgs):
        ratio = im.width / im.height
        target_w = card_w
        target_h = int(round(target_w / ratio))
        if target_h > max_h:
            target_h = max_h
            target_w = int(round(target_h * ratio))

        resized = im.resize((target_w, target_h), Image.Resampling.LANCZOS)
        x = margin_x + idx * (card_w + gap) + (card_w - target_w) // 2
        y = (canvas_h - target_h) // 2

        # Soft drop shadow
        draw.rectangle([x + 10, y + 12, x + target_w + 10, y + target_h + 12], fill=(216, 209, 196))
        canvas.paste(resized, (x, y))
        draw.rectangle([x, y, x + target_w, y + target_h], outline=(210, 201, 186), width=2)

    output_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_png, format="PNG", optimize=True)

    # Clean temp pngs
    for f in tmp_dir.glob("*.png"):
        f.unlink()
    tmp_dir.rmdir()
    return output_png


def main() -> None:
    brand = yaml.safe_load((REPO_ROOT / "brand.yaml").read_text(encoding="utf-8"))
    brand_name = brand["brand"]["name"]

    lead_html = build_lead_magnet_html(brand_name)
    flagship_html = build_flagship_system_html(brand_name)

    for size_key in PAPER_SIZES:
        p1 = DIST_DIR / f"CalmHearth_15-Minute-Evening-Reset_{size_key}.pdf"
        p2 = DIST_DIR / f"CalmHearth_Calm-Minimalist-Home-System_{size_key}.pdf"
        render_pdf(lead_html, size_key, p1)
        render_pdf(flagship_html, size_key, p2)
        print(f"Built ({size_key}): {p1.name}, {p2.name}")

    # Generate studio listing mockups from the US-Letter editions
    lead_us = DIST_DIR / "CalmHearth_15-Minute-Evening-Reset_US-Letter.pdf"
    flagship_us = DIST_DIR / "CalmHearth_Calm-Minimalist-Home-System_US-Letter.pdf"

    m1 = build_mockup_preview(lead_us, PREVIEWS_DIR / "lead_magnet_preview.png", [1, 2])
    m2 = build_mockup_preview(flagship_us, PREVIEWS_DIR / "calm_home_system_preview.png", [1, 3, 6])
    print(f"Built mockups: {m1}, {m2}")


if __name__ == "__main__":
    main()
