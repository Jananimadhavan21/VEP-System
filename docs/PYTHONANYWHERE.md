# Hosting on PythonAnywhere

Replace `USERNAME` with your PythonAnywhere username.

1. **Files** page: upload `vep_upload.zip` to `/home/USERNAME`.
2. **Consoles** page: open a **Bash** console and run:

       cd ~ && unzip -n vep_upload.zip
       mkvirtualenv --python=/usr/bin/python3.13 vep-env
       pip install --no-cache-dir -r ~/vep/requirements-server.txt
       cd ~/vep && python deploy_setup.py

   The last command creates `.env` with a new secret key and asks for new passwords. Passwords stay hidden while you type.
3. **Web** page: **Add a new web app** > your free domain > **Manual configuration** > **Python 3.13**. Then set:

   | Setting | Value |
   |---|---|
   | Source code | `/home/USERNAME/vep` |
   | Working directory | `/home/USERNAME/vep` |
   | Virtualenv | `/home/USERNAME/.virtualenvs/vep-env` |
   | Static files: URL | `/static/` |
   | Static files: directory | `/home/USERNAME/vep/app/static` |
   | Force HTTPS | Enabled |

4. Open the **WSGI configuration file** link, replace everything in it with the three lines printed by `deploy_setup.py`, and save.
5. Press **Reload**.

Do not map `instance/uploads` as static files. Uploaded documents must only be served to signed-in users.

## Settings in `.env`

`VEP_PRODUCTION=1`, `VEP_SECRET_KEY`, `VEP_ALLOWED_HOSTS` (comma-separated) and `TZ`. Any value of `config.ini` can be set here too, for example `VEP_DATABASE_PASSWORD`. Never share this file.

## Later updates

Replace only code files (`app/`), then press **Reload**. Never upload `instance/` again: it would replace the live data. Download a backup first under Settings > Download backup.

## If something goes wrong

Open the **error log** link on the Web page and read the last lines.
