# Google Sheets Setup Guide (`HICKS – AMAZON COMMAND CENTRE DATABASE`)

Follow these steps to provision the Google Sheets primary storage layer securely with least-privilege access.

---

## Step 1: Create or Select a Google Cloud Project
1. Sign in to the [Google Cloud Console](https://console.cloud.google.com/).
2. Click **Select a project** → **New Project**.
3. Name it `hicks-amazon-command-centre` and click **Create**.
4. Ensure the new project is active in the top project selector.

## Step 2: Enable the Google Sheets API (and Drive API if needed)
1. Navigate to **APIs & Services** → **Library**.
2. Search for **Google Sheets API** and click **Enable**.
3. *(Optional)* Only if approved report-file archival in Google Drive is enabled later, search for **Google Drive API** and enable it. Otherwise leave it disabled for least privilege.

## Step 3: Create a Service Account
1. Go to **IAM & Admin** → **Service Accounts**.
2. Click **+ Create Service Account**.
3. Name: `hicks-sheets-sync` (ID e.g. `hicks-sheets-sync@hicks-amazon-command-centre.iam.gserviceaccount.com`).
4. Click **Create and Continue**.
5. **Do not** grant project-wide Owner/Editor IAM roles here (no Google Cloud project-level permissions are required for Sheets API access to a shared spreadsheet). Click **Done**.

## Step 4: Generate the Service Account Key (Never Commit to GitHub)
1. Click the newly created service account → **Keys** tab → **Add Key** → **Create new key** → **JSON**.
2. Download the `.json` file to a secure local folder outside the git repository (or ensure it matches `*service-account*.json` in `.gitignore`).
3. **Production (Render)**: Minify the JSON into a single line and paste it into the Render Environment Variable `GOOGLE_SERVICE_ACCOUNT_JSON`.
4. **Never** commit the JSON file to GitHub or copy it into `frontend/`.

## Step 5: Create & Share the Central Spreadsheet
1. Open Google Sheets and create a new blank spreadsheet.
2. Rename the spreadsheet exactly to:
   `HICKS – AMAZON COMMAND CENTRE DATABASE`
3. Copy the **Spreadsheet ID** from the URL:
   `https://docs.google.com/spreadsheets/d/<GOOGLE_SPREADSHEET_ID>/edit`
4. Click **Share** (top-right).
5. Paste the Service Account email (`...@...iam.gserviceaccount.com`), choose **Editor**, uncheck *Notify people*, and click **Share**.
   - **Least Privilege**: Only this single spreadsheet is shared with the service account.

## Step 6: Configure Backend Environment & Initialize Tabs
1. Set `GOOGLE_SERVICE_ACCOUNT_JSON` and `GOOGLE_SPREADSHEET_ID` in Render (or local `.env` for dev).
2. In Phase 2, running the backend bootstrap command (`python -m app.integrations.google_sheets.bootstrap`) will verify connectivity, create any missing tabs from the 16-tab schema (`SKU_MASTER` through `CONFIG`), write row-1 headers, and run a non-destructive read/write verification check.
