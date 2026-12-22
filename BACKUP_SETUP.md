# Automatic backup of learned data (Streamlit Cloud)

Streamlit Cloud erases local files whenever the app restarts. The app therefore saves what it learned
(`learned.json`) in a separate branch of your GitHub repository (default branch name: `learned-data`), and restores it on its own.
The branch is not the one the app is deployed from, so saving never restarts the app.

1. GitHub -> Settings -> Developer settings -> Personal access tokens -> Fine-grained tokens -> Generate new token.
   Repository access: only the app's repository. Permission: **Contents = Read and write**.
2. Streamlit Cloud -> your app -> Settings -> Secrets, add:

       GITHUB_TOKEN = "github_pat_..."
       GITHUB_REPO = "your-user/your-repo"

3. Reboot the app. In the sidebar, open "Learned: ..." and check it says "Automatic backup is ON".
