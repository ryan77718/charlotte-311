# Build the Charlotte 311 report in Power BI

You build this one yourself, so the Power BI work on your résumé is yours. Allow about an hour. Each part ends with a check number, so you always know you're on track.

If anything on screen doesn't match these steps, take a screenshot (Windows key + Shift + S) and paste it to Claude. Power BI's menus move around between versions.

**What you'll end up with:** a two-page report.

1. **Overview**: 311 requests by year, by district and by type.
2. **Repeat misses**: the street blocks with repeated missed pickups, filterable by district.

---

## Part 1. Open Power BI Desktop

1. Click **Start**, type `Power BI`, and open **Power BI Desktop**.
2. If a sign-in window appears, close it with the **X**. You don't need an account to build a report on your own computer.
3. Close any "What's new" or welcome screen, then click **Blank report**.

---

## Part 2. Load the five tables

You'll do the same steps five times, once per file.

1. On the **Home** tab at the top, click the arrow under **Get data**, then **More...** at the bottom of the list.
2. In the search box at the top left, type `Parquet`.
3. Click **Parquet**, then **Connect**.
4. In the **URL** box, paste the first path below, then click **OK**.
5. If it asks how to sign in, choose **Anonymous** and click **Connect**.
6. A preview of the table appears. Click **Load**. The biggest file (requests) takes a minute.

Repeat steps 1 to 6 for each path:

```
C:\Users\USER\Desktop\Charlotte_311\powerbi\requests.parquet
```
```
C:\Users\USER\Desktop\Charlotte_311\powerbi\request_types.parquet
```
```
C:\Users\USER\Desktop\Charlotte_311\powerbi\places.parquet
```
```
C:\Users\USER\Desktop\Charlotte_311\powerbi\dates.parquet
```
```
C:\Users\USER\Desktop\Charlotte_311\powerbi\missed_street_blocks.parquet
```

**Check the table names.** The **Data** pane on the right should list `dates`, `missed_street_blocks`, `places`, `request_types` and `requests`. If one has a different name, double-click the name and type the one above. The formulas in Part 4 need these exact names.

> **Check:** five tables in the Data pane.

---

## Part 3. Connect the tables (the model)

This is the "star": `requests` in the middle, the three lookup tables around it.

1. On the far left edge there's a column of icons. Click the one that looks like three connected boxes: **Model view**.
2. Power BI often draws the lines itself. Look for three lines from `requests` to `request_types`, `places` and `dates`.
3. For any missing line, drag the column from `requests` onto the matching column in the other table:
   - `requests` → **request_type_id** onto `request_types` → **request_type_id**
   - `requests` → **place_id** onto `places` → **place_id**
   - `requests` → **date** onto `dates` → **date**

   When a box pops up, check that it says **Many to one (\*:1)**, then click **Save** (or **OK**).
4. `missed_street_blocks` stays on its own, with no lines. That's intended: it's already a summary.

**Make `dates` the official calendar:**

5. Click the **dates** table header so it's selected.
6. At the top, click the **Table tools** tab, then **Mark as date table**. Choose the **date** column, then **OK** (or **Save**).

**Make months sort July to June, not alphabetically:**

7. Click the left-edge icon that looks like a grid: **Table view**. In the Data pane on the right, click **dates**.
8. Click the **month_name** column header.
9. On the **Column tools** tab, click **Sort by column**, then **fiscal_month_no**.

> **Check:** in Model view, three lines run from `requests` to the three lookup tables.

---

## Part 4. Add three measures

A measure is a saved calculation. You'll type three short formulas, which are your first DAX.

1. Go back to **Report view**: the top icon on the left edge, which looks like a bar chart.
2. In the Data pane, click **requests** so it's selected.
3. On the **Home** tab, click **New measure**. A formula bar opens across the top.
4. Delete what's there, paste the first formula below, and press **Enter**.
5. Repeat steps 2 to 4 for the other two formulas.

```
Requests = COUNTROWS(requests)
```
```
Missed reports = CALCULATE([Requests], request_types[is_missed_collection] = TRUE())
```
```
Repeat-miss blocks = CALCULATE(COUNTROWS(missed_street_blocks), missed_street_blocks[is_repeat_block] = TRUE())
```

What they mean:
- **Requests** counts the rows in the requests table.
- **Missed reports** is the same count, kept to the missed-collection request types.
- **Repeat-miss blocks** counts street blocks with misses on 3 or more separate weeks.

> **Check:** three calculator icons appear under **requests** in the Data pane.

---

## Part 5. Page 1: Overview

You add a visual by clicking its icon in the **Visualizations** pane (right side, next to Data), then dragging fields from the Data pane into the boxes underneath it. Click on empty canvas first each time, so you start a new visual instead of changing the last one.

**A. Year picker (slicer)**
1. Click the **Slicer** icon (a funnel over a small table).
2. Drag `dates` → **fiscal_year_label** into **Field**. It shows as a list of checkboxes.
3. Make it a dropdown that picks one year:
   - With the slicer selected, click the **paintbrush** icon at the top of the Visualizations pane (**Format visual**).
   - Open **Slicer settings** → **Options**, and set **Style** to **Dropdown**.
   - Open **Slicer settings** → **Selection**, and turn on **Single select**.
4. Pick **FY2026** in the dropdown.

Power BI remembers a slicer's style even when you change its field, so if a slicer ever looks wrong, change **Style** rather than starting over.

**B. Two number cards**
4. Click empty canvas, then the **Card** icon (a square with "123").
5. Drag the **Requests** measure into **Fields**. Move the card next to the slicer.
6. Click empty canvas and make a second card with **Missed reports**.
7. Show full numbers instead of "368K". Newer cards shorten numbers and don't always offer a setting to stop it, so give each card a measure that is already written out in full:
   - Click **requests** in the Data pane, then **Calculations** → **New measure** on the Home tab.
   - Paste this and press **Enter**:
     ```
     Requests (full) = FORMAT([Requests], "#,0")
     ```
   - Make another the same way:
     ```
     Missed reports (full) = FORMAT([Missed reports], "#,0")
     ```
   - Click the Requests card. In the Visualizations pane, click the **first** icon (**Build visual**), click the **X** next to **Requests**, and drag **Requests (full)** into its place.
   - Do the same on the Missed reports card with **Missed reports (full)**.

   `FORMAT` turns the number into text exactly as written ("368,099"), so the card can't shorten it.

> **Check:** with **FY2026** picked, Requests shows **368,099** and Missed reports shows **14,174**.

**C. Requests by district**
7. Click empty canvas, then **Clustered column chart**.
8. Drag `places` → **council_district** into **X-axis**, and **Requests** into **Y-axis**.
   - Power BI sorts the columns tallest first. To put the districts in order 1 to 7, hover over the chart and click **...** (More options) at its top right, point to **Sort axis** and click **council_district**. Then open **...** → **Sort axis** again and click **Sort ascending**.

> **Check:** District 1 in 2026 is **53,651**. Hover over its column to see the exact number.

**D. What people ask for**
9. Click empty canvas, then **Clustered bar chart**.
10. Drag `request_types` → **type_group** into **Y-axis**, and **Requests** into **X-axis**.
11. Bulky item pickup should be the longest bar by far, about two-thirds of everything.

**E. Missed pickups over time, unaffected by the year picker**
12. Click empty canvas, then **Line chart**.
13. Drag `dates` → **fiscal_year_label** into **X-axis** (the top box), and **Missed reports** into **Y-axis**.
    - Use **fiscal_year_label** ("FY2026"), not **fiscal_year**. Power BI treats the plain number as something to add up.
    - If **Y-axis** shows "Sum of fiscal_year", a year went into the wrong box: click its **X** and drag it into **X-axis** instead.
14. The line shows a single point, because the slicer is filtering it to 2026. Fix it:
    - If **Edit interactions** is already highlighted on the Format tab, click it once to turn it off.
    - Click the slicer itself (the year picker), so the slicer is the selected visual.
    - On the **Format** tab at the top, click **Edit interactions**.
    - Little icons appear over each visual. On the line chart, click the circle with a line through it (**None**).
    - Click **Edit interactions** again to turn it off.
15. Put the years in order. Power BI sorts by the biggest value first, which scrambles the years:
    - Hover over the line chart and click the **...** (More options) at its top right.
    - Point to **Sort axis** and click **fiscal_year_label**.
    - Open **...** → **Sort axis** again and click **Sort ascending**.
16. The line now runs FY2017 to FY2027, left to right, and peaks at FY2023. FY2027 dips because that year has only just started.

**F. Name the page**
17. At the bottom, double-click **Page 1** and type `Overview`.

---

## Part 6. Page 2: Repeat misses

1. At the bottom, click the **+** to add a page. Double-click its tab and name it `Repeat misses`.

**A. Two slicers**
2. Make a slicer with `missed_street_blocks` → **fiscal_year** and pick **2026**.
3. Make a second slicer with `missed_street_blocks` → **council_district**.

**B. A card**
4. Make a new measure, `Repeat-miss blocks (full) = FORMAT([Repeat-miss blocks], "#,0")`, as in Part 5, and put it on a card.

> **Check:** with 2026 picked and no district picked, the card shows **1,016**. Pick district **1**: it shows **182**.

**C. The list of blocks**
5. Click empty canvas, then **Table** (the icon that looks like a grid).
6. Drag these from `missed_street_blocks`, in this order: **street_block**, **zip_code**, **council_district**, **weeks_with_a_miss**, **incidents**, **addresses_reporting**, **most_addresses_in_one_week**, **services**.
7. The table starts as a small box that shows only one column. Click its outer edge (not a row), then drag its bottom-right corner down and to the right until every column shows.
   - Clicking a row filters the rest of the page to that one block, which can blank out the card. Step 10 stops that.
   - Power BI names the number columns "Sum of incidents" and so on. Each row is one block, so each "sum" is just that block's own number.
8. Show only repeat-miss blocks:
   - Open the **Filters** pane (between the canvas and Visualizations).
   - Under **Filters on this visual**, find **is_repeat_block**. If it isn't listed, drag it there from the Data pane.
   - Tick **True**.
   - If is_repeat_block also shows up as a table column reading "True" on every row, that's fine. Leave it.
9. Click the **Sum of incidents** column header in the table to sort, and click again if needed so the biggest numbers are at the top.
10. Optional: stop clicks in the table from changing the card. If you skip this, avoid clicking rows in the table, and if you do click one, click it again to unselect it.
    - On the **View** tab, click **Selection**. In the list that opens, click the word **Table**. A **Format** tab then appears at the top, after **Help**. It only shows while a visual is selected.
    - Click the **Format** tab, then **Edit interactions**.
    - On the card, click the circle with a line through it (**None**).
    - Click **Edit interactions** again to turn it off. Close the Selection list with its **X**.

> **Check:** with 2026 and district 1 picked, the top row is the **700 block of MARSH RD**, ZIP 28209, with **18** incidents.

---

## Part 7. Save

1. **File** → **Save as** → **Browse this device** (or **Browse**).
2. Go to **Desktop** → **Charlotte_311** → **powerbi**.
3. Name it `Charlotte 311` and click **Save**.

The saved file holds a copy of the data, so it stays on this computer: it's set to stay out of git.

---

## What you can say you did

All of these are true once you've finished:

- Loaded 3.5 million City of Charlotte 311 records into Power BI from Parquet files.
- Built a star-schema model: a fact table, three dimension tables, many-to-one relationships, and a marked date table with fiscal-year sorting.
- Wrote DAX measures, including filtered counts with `CALCULATE`.
- Built a two-page report with slicers, cards, bar, column, line and table visuals, and edited visual interactions.

Run the same check numbers again any time you change something. If they still match, the report is telling the truth.
