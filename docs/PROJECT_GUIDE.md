# Project guide

## 1. What the system does

It stores vendor and purchase records, takes a purchase from request to invoice, scores vendors with open formulas, predicts delivery delay and quality risk for a new order, and explains its ranking. A person always makes the final selection.

## 2. Features from the specification

| No. | Feature | Where to find it |
|---|---|---|
| 1 | Admin dashboard | Dashboard |
| 2 | Vendor management | Vendor Management: details, categories, status, certificates, contracts, linked history |
| 3 | Procurement management | Requisitions, Approvals, Purchase Orders, Transaction History |
| 4 | Quotation management | Quotation Management: RFQ, quote entry with file, comparison |
| 5 | Vendor performance evaluation | Vendor Evaluation, and each vendor's page |
| 6 | Historical trend analysis | Performance Trends |
| 7 | Delivery delay prediction (ML) | Delay and Quality Prediction |
| 8 | Quality risk prediction (ML) | Delay and Quality Prediction |
| 9 | Vendor risk classification | Vendor Evaluation and vendor pages, with reasons |
| 10 | Vendor recommendation | Vendor Recommendations, and each open RFQ |
| 11 | Explainable AI | "Why this delay?" charts on the prediction page |
| 12 | Vendor comparison | Vendor Comparison |
| 13 | Procurement analytics | Procurement Analytics |
| 14 | Performance alerts | Performance Alerts; limits are in Settings |
| 15 | Transaction reports | Reports: Excel, PDF and CSV |
| 16 | Model performance monitoring | Model Monitoring |

## 3. Features added beyond the specification

1. **Two-level approval.** Orders above a limit need a manager; larger ones also need an administrator. Nobody can approve their own request.
2. **Vendor portal.** Vendors log in, send quotes, confirm orders and see their own scores. They cannot see other vendors.
3. **Goods receipt and inspection.** Part deliveries, rejected and returned quantities, defect type.
4. **Three-way invoice match.** Compares the invoice with the order price and the accepted quantity, and blocks payment of a mismatch without a reason.
5. **Budget tracking** by category, with warnings and the effect of each order shown at approval.
6. **Review flags.** Unusual prices, possible split orders, repeated invoices.
7. **Spend forecast.** Four methods are tested on the last six months; the best one is used.
8. **What-if sliders.** Change the priorities and see the ranking move.
9. **Decision record.** The ranking at the moment of selection and the buyer's reason are stored.
10. **Vendor dependence (HHI).** Shows categories that rely too much on one vendor.
11. **Document and contract expiry.** An expired mandatory document blocks new awards.
12. **Import from Excel or CSV** with a check of every row, plus a data quality report.
13. **Tamper-evident audit log.** Each entry includes a hash of the one before it.
14. **Offline question box.** Keyword matching to fixed queries. It is not a language model.
15. **Usual-price guide** for negotiation, purchase order PDF, database backup, dark mode, mobile layout.

## 4. Technology

| Part | Used |
|---|---|
| Frontend | HTML, CSS, Bootstrap 5.3, JavaScript |
| Charts | Own small SVG library (`app/static/js/charts.js`), used in place of Chart.js so that charts work offline |
| Backend | Python, Flask |
| Database | SQLite by default; MySQL through `config.ini` |
| Data and ML | pandas, NumPy, scikit-learn |
| Explainability | Own exact Shapley value calculation, used in place of the SHAP package |
| Files | openpyxl (Excel), ReportLab (PDF) |

### Using MySQL

1. In MySQL, run `CREATE DATABASE vendor_procurement CHARACTER SET utf8mb4;`
2. In `config.ini`, set `type = mysql` and fill in the user and password.
3. Start the application. It creates the tables.

The same SQL is written for both databases, but automated tests were only run on SQLite. Test MySQL on your computer before your demonstration.

## 5. Folder structure

    run.py                  starts the application
    config.ini              database type and port
    app/db.py               tables and database access
    app/seed.py             sample data generator
    app/routes/             pages (core, buying, intel, admin, portal)
    app/services/ml.py      models, testing, explanations
    app/services/scoring.py vendor scores, trends, risk rules
    app/services/recommend.py  quotation ranking
    app/services/insights.py   alerts, flags, budgets, forecast
    app/templates/          HTML pages
    tests/test_app.py       automated tests
    instance/               created at first start: database, models, uploads

## 6. Formulas

**Vendor score** is the weighted average of:

- Price = average of (lowest quote in the RFQ / vendor's quote) x 100
- Quality = 100 - 5 x rejection %
- Delivery = % of completed orders received on or before the promised date
- Fulfilment = received quantity / ordered quantity x 100
- Reliability = 100 - 8 x standard deviation of delay in days

Results stay between 0 and 100. A part with no data is left out and the other weights are scaled up.

**Vendor risk** uses rules: on-time rate below 80% (+1) or 60% (+2); rejection above 3% (+1) or 6% (+2); deteriorating trend (+1); two or more overdue orders (+1); expired mandatory document (+1). 0-1 is low, 2-3 medium, 4 or more high.

**Recommendation score** is the weighted average of price, past quality, past on-time rate, predicted delay (100 - 10 x days late), predicted quality risk (100 - probability %) and payment days. A quote is not eligible when the vendor is not active, a mandatory document has expired, the vendor is not registered for the category, the specification is not met, or the quote has expired.

## 7. Machine learning design

- **Delay target:** actual delivery date minus promised date. Early deliveries are negative. For part deliveries, the last receipt counts. Cancelled orders are left out.
- **Quality target:** 1 when the rejected quantity is above 5% of the inspected quantity.
- **Prediction time:** the day the order is placed.
- **Inputs (11):** category, order size vs usual, order value, promised lead time, price vs usual, month, vendor average delay, vendor on-time rate, delay in the last 5 orders, inspection failure rate, open orders.
- **No leakage:** vendor history only includes orders delivered before the order date. `test_05_no_data_leakage` checks this.
- **Split:** the most recent 25% of orders are the test period. Training orders whose result was not yet known at that point are left out.
- **Selection:** Random Forest, Gradient Boosting and Ridge Regression are compared for delay; Random Forest and Logistic Regression for quality. The choice uses time-ordered validation inside the training period, not the test period.
- **Baselines:** average of all orders, and the vendor's own average. If the model does not beat them on the test period, the application uses the baseline.
- **Final model:** after testing, the chosen method is trained again on all usable records.
- **Minimum data:** 100 completed orders for delay; 200 inspected orders with 30 failures for quality. These are limits chosen for this project, not universal rules.

### Limits to mention

- The sample data is generated by a program, so its accuracy numbers say nothing about a real company.
- Shapley values describe the model. They do not prove cause.
- The test period is also used to decide between model and baseline, so the reported gain can be slightly optimistic.
- The quality model misses some real issues and raises false warnings. Inspection is still needed.

## 8. Viva questions

**Why use ML when people can compare vendors?** People can compare quotes and past delays. ML is tested here for one task: estimating the delay of a single new order from many facts at once. It is only used when it beats a simple average on later orders.

**Why not a random train/test split?** It would mix future orders into training. The real task is to predict the future, so the test uses the latest orders.

**What are MAE and RMSE?** MAE is the average size of the error in days. RMSE gives more weight to large errors.

**Why precision and recall, not accuracy?** Most orders have no quality issue. A model that always says "fine" would have high accuracy and find nothing.

**What is a Shapley value?** The average change in the prediction when a fact is added, over all possible orders of adding facts. The starting value plus all changes equals the prediction.

**Does the system choose the vendor?** No. It ranks and explains. A person selects and writes a reason, and another person approves larger orders.

**What happens with little data?** The models are not trained. The system shows historical averages and says so.

**How is it secured?** Hashed passwords that only an administrator can change or reset, a 10-minute lock after five wrong attempts, role checks on each page, form tokens (CSRF), parameterised SQL, limited upload types and an audit log.

## 9. Tests

In a command window in this folder:

    venv\Scripts\python.exe -m unittest tests.test_app -v

Ten tests cover all pages, access rules, the full buying cycle, leakage, explanations, import, settings and an empty system.

## 10. Before real use

This is an academic project. Change all demo passwords, keep it on one computer or a private network, add HTTPS if others connect, and make regular backups. "Mark paid" only records a payment; no money is moved.

## Third-party files included

Bootstrap 5.3.2 with the Bootswatch Cerulean theme (MIT) and Font Awesome Free (icons CC BY 4.0, font SIL OFL 1.1, code MIT).
