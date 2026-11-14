import os
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import flet as ft
from database import SessionLocal
import crud
import schemas

def format_local_datetime(dt: datetime) -> str:
    """
    Convertit un datetime UTC (stocké en base SQL) en heure locale
    en tenant compte du fuseau horaire et de l'alternance heure d'hiver / heure d'été (CET/CEST),
    puis le formate sous la forme 'JJ/MM HH:MM'.
    """
    if not dt:
        return "-"
    # Si le datetime est naïf (cas de SQLite / datetime.utcnow), on l'associe au fuseau UTC
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    try:
        tz_name = os.getenv("APP_TIMEZONE") or os.getenv("TIMEZONE") or "Europe/Paris"
        tz = ZoneInfo(tz_name)
        dt_local = dt.astimezone(tz)
    except Exception:
        dt_local = dt.astimezone()  # Fallback sur le fuseau horaire local du système
    return dt_local.strftime("%d/%m %H:%M")

def mask_telephone(tel: str) -> str:
    """Masque tous les chiffres d'un numéro de téléphone par des astérisques, sauf les 2 derniers."""
    if not tel:
        return ""
    digits_indices = [i for i, c in enumerate(tel) if c.isdigit()]
    if len(digits_indices) <= 2:
        return tel
    last_two_indices = set(digits_indices[-2:])
    return "".join(c if (not c.isdigit() or i in last_two_indices) else "*" for i, c in enumerate(tel))

async def flet_main(page: ft.Page):
    page.title = "Atelier Blanc - Modèle vivant"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 12
    page.scroll = ft.ScrollMode.AUTO

    # Variable pour mémoriser le vrai numéro de téléphone lors de l'auto-complétion
    real_telephone = [None]

    # Form fields : Email en tête, puis Prénom, puis Nom
    txt_email = ft.TextField(
        label="Adresse Email *",
        width=350,
        hint_text="Entrez votre email pour auto-compléter",
        autofocus=True
    )
    txt_prenom = ft.TextField(label="Prénom *", width=350)
    txt_nom = ft.TextField(label="Nom *", width=350)
    txt_tel = ft.TextField(label="Téléphone", width=350)
    
    # Si l'utilisateur modifie manuellement le téléphone dans le formulaire
    def on_tel_changed(e):
        if "*" not in (txt_tel.value or ""):
            real_telephone[0] = txt_tel.value.strip() if txt_tel.value else None

    txt_tel.on_change = on_tel_changed
    
    dd_session = ft.Dropdown(
        label="Session d'atelier *",
        hint_text="Sélectionnez un atelier...",
        width=350,
        options=[]
    )

    # Message feedback
    status_text = ft.Text(value="", color=ft.colors.GREEN_700, weight=ft.FontWeight.BOLD)

    # Suivi de l'email auto-complété
    autocompleted_email = [None]

    # Auto-complétion dès que l'adresse email est saisie ou modifiée
    async def email_changed(e):
        email_val = (txt_email.value or "").strip().lower()
        if "@" in email_val and "." in email_val:
            db = SessionLocal()
            try:
                user = crud.get_user_by_email(db, email_val)
                if user:
                    txt_prenom.value = user.prenom or ""
                    txt_nom.value = user.nom or ""
                    # Mémoriser le vrai numéro et n'afficher que le numéro masqué dans le formulaire
                    real_telephone[0] = user.telephone
                    txt_tel.value = mask_telephone(user.telephone)
                    status_text.value = f"Utilisateur reconnu : {user.prenom} {user.nom}"
                    status_text.color = ft.colors.BLUE_700
                    autocompleted_email[0] = email_val
                    await page.update_async()
                    return
                else:
                    # L'email est valide mais n'existe pas en base
                    if autocompleted_email[0] is not None:
                        txt_prenom.value = ""
                        txt_nom.value = ""
                        txt_tel.value = ""
                        real_telephone[0] = None
                        status_text.value = ""
                        autocompleted_email[0] = None
                        await page.update_async()
                        return
            finally:
                db.close()
        else:
            # L'email a été effacé ou n'est plus une adresse valide
            if autocompleted_email[0] is not None:
                txt_prenom.value = ""
                txt_nom.value = ""
                txt_tel.value = ""
                real_telephone[0] = None
                status_text.value = ""
                autocompleted_email[0] = None
                await page.update_async()

    txt_email.on_change = email_changed
    txt_email.on_blur = email_changed

    # Dictionnaires pour stocker les tables principales et d'attente par session_id
    main_tables = {}
    wait_tables = {}
    wait_containers = {}

    # État booléen du mode administrateur
    is_admin = [False]

    tabs_control = ft.Tabs(
        selected_index=0,
        animation_duration=200,
        scrollable=True,
        height=480,
        tabs=[]
    )

    def create_table(is_waitlist=False):
        cols = [
            ft.DataColumn(ft.Text("Rang" if is_waitlist else "N°")),
            ft.DataColumn(ft.Text("Nom")),
            ft.DataColumn(ft.Text("Prénom")),
        ]
        if is_admin[0]:
            cols.append(ft.DataColumn(ft.Text("Email")))
            cols.append(ft.DataColumn(ft.Text("Téléphone")))
        cols.append(ft.DataColumn(ft.Text("Date")))
        if is_admin[0]:
            cols.append(ft.DataColumn(ft.Text("Action")))
        return ft.DataTable(
            column_spacing=18,
            columns=cols,
            rows=[]
        )

    async def load_data():
        db = SessionLocal()
        try:
            sessions = crud.get_sessions(db)
            
            # Update dropdown options if needed
            dd_options = [ft.dropdown.Option(key=str(s.id), text=f"{s.atelier} (Capacité : {s.capacity} places)") for s in sessions]
            dd_session.options = dd_options
            if dd_session.value and not any(opt.key == dd_session.value for opt in dd_options):
                dd_session.value = None

            # Rebuild tabs if session list changed
            existing_tabs_keys = list(main_tables.keys())
            current_session_ids = [s.id for s in sessions]

            if set(existing_tabs_keys) != set(current_session_ids):
                main_tables.clear()
                wait_tables.clear()
                wait_containers.clear()
                tabs_control.tabs.clear()

                for sess in sessions:
                    tbl_main = create_table(is_waitlist=False)
                    tbl_wait = create_table(is_waitlist=True)
                    main_tables[sess.id] = tbl_main
                    wait_tables[sess.id] = tbl_wait

                    wait_box = ft.Column([
                        ft.Row([
                            ft.Icon(ft.icons.HOURGLASS_TOP, color=ft.colors.ORANGE_800, size=20),
                            ft.Text("Liste d'attente", weight=ft.FontWeight.BOLD, size=16, color=ft.colors.ORANGE_900),
                        ], spacing=8),
                        ft.Row([tbl_wait], scroll=ft.ScrollMode.AUTO)
                    ], visible=False, spacing=10)
                    wait_containers[sess.id] = wait_box

                    tab_content = ft.Container(
                        content=ft.Column([
                            ft.Row([
                                ft.Icon(ft.icons.CHECK_CIRCLE, color=ft.colors.GREEN_700, size=20),
                                ft.Text("Inscrits confirmés (Places principales)", weight=ft.FontWeight.BOLD, size=16, color=ft.colors.GREEN_900),
                            ], spacing=8),
                            ft.Row([tbl_main], scroll=ft.ScrollMode.AUTO),
                            ft.Divider(height=20),
                            wait_box
                        ], scroll=ft.ScrollMode.AUTO),
                        padding=10
                    )

                    tabs_control.tabs.append(
                        ft.Tab(
                            text=f"{sess.atelier}",
                            content=tab_content
                        )
                    )

            # Reset table rows
            for tbl in main_tables.values():
                tbl.rows.clear()
            for tbl in wait_tables.values():
                tbl.rows.clear()

            # Remplir les tables par session selon l'ordre d'inscription (id croissant)
            for i, sess in enumerate(sessions):
                regs = crud.get_registrations_by_session(db, sess.id)
                capacity = sess.capacity

                main_regs = regs[:capacity]
                wait_regs = regs[capacity:]

                def make_delete_handler(r_id):
                    async def delete_click(e):
                        db_del = SessionLocal()
                        try:
                            crud.delete_registration(db_del, r_id)
                            status_text.value = f"Inscription #{r_id} supprimée avec succès."
                            status_text.color = ft.colors.ORANGE_700
                        finally:
                            db_del.close()
                        await load_data()
                        await page.update_async()
                        await page.pubsub.send_others_async("refresh")
                    return delete_click

                # 1. Remplissage des inscrits confirmés (email et téléphone affichés en mode admin uniquement)
                for idx, reg in enumerate(main_regs, start=1):
                    user = reg.user
                    date_str = format_local_datetime(reg.created_at)
                    cells = [
                        ft.DataCell(ft.Text(f"#{idx}")),
                        ft.DataCell(ft.Text(user.nom if user else "-")),
                        ft.DataCell(ft.Text(user.prenom if user else "-")),
                    ]
                    if is_admin[0]:
                        cells.append(ft.DataCell(ft.Text(user.email if user else "-")))
                        cells.append(ft.DataCell(ft.Text(user.telephone or "-")))
                    cells.append(ft.DataCell(ft.Text(date_str)))
                    if is_admin[0]:
                        cells.append(
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.icons.DELETE,
                                    icon_color=ft.colors.RED_400,
                                    tooltip="Supprimer l'inscription",
                                    on_click=make_delete_handler(reg.id)
                                )
                    )
                        )
                    row = ft.DataRow(cells=cells)
                    main_tables[sess.id].rows.append(row)

                # 2. Remplissage de la liste d'attente (email et téléphone affichés en mode admin uniquement)
                for idx, reg in enumerate(wait_regs, start=1):
                    user = reg.user
                    date_str = format_local_datetime(reg.created_at)
                    cells = [
                        ft.DataCell(ft.Text(f"Attente #{idx}", color=ft.colors.ORANGE_800, weight=ft.FontWeight.BOLD)),
                        ft.DataCell(ft.Text(user.nom if user else "-")),
                        ft.DataCell(ft.Text(user.prenom if user else "-")),
                    ]
                    if is_admin[0]:
                        cells.append(ft.DataCell(ft.Text(user.email if user else "-")))
                        cells.append(ft.DataCell(ft.Text(user.telephone or "-")))
                    cells.append(ft.DataCell(ft.Text(date_str)))
                    if is_admin[0]:
                        cells.append(
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.icons.DELETE,
                                    icon_color=ft.colors.RED_400,
                                    tooltip="Supprimer de la liste d'attente",
                                    on_click=make_delete_handler(reg.id)
                                )
                    )
                        )
                    row = ft.DataRow(cells=cells)
                    wait_tables[sess.id].rows.append(row)

                # Rendre visible ou cacher la section liste d'attente
                wait_containers[sess.id].visible = len(wait_regs) > 0

                # Titre de l'onglet avec résumé
                tab_label = f"{sess.atelier} ({len(main_regs)}/{capacity})"
                if wait_regs:
                    tab_label += f" [+ {len(wait_regs)} en attente]"
                tabs_control.tabs[i].text = tab_label

        finally:
            db.close()

    async def submit_click(e):
        if not txt_email.value or not txt_prenom.value or not txt_nom.value:
            status_text.value = "Veuillez remplir tous les champs obligatoires (*)."
            status_text.color = ft.colors.RED
            await page.update_async()
            return

        if not dd_session.value:
            status_text.value = "Veuillez sélectionner une session d'atelier (*)."
            status_text.color = ft.colors.RED
            await page.update_async()
            return

        db = SessionLocal()
        try:
            session_id = int(dd_session.value)
            email_clean = txt_email.value.strip().lower()
            prenom_clean = txt_prenom.value.strip()
            nom_clean = txt_nom.value.strip()

            sess = crud.get_session_by_id(db, session_id)
            sess_name = sess.atelier if sess else "cette session"

            # Vérifier si l'utilisateur est déjà inscrit à cette même session
            existing_reg = crud.is_user_registered_to_session(db, email_clean, session_id)
            if existing_reg:
                regs = crud.get_registrations_by_session(db, session_id)
                pos = next((i for i, r in enumerate(regs, 1) if r.id == existing_reg.id), None)
                if sess and pos and pos > sess.capacity:
                    rang_attente = pos - sess.capacity
                    status_text.value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}' (Liste d'attente #{rang_attente})."
                elif pos:
                    status_text.value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}' (Place confirmée #{pos})."
                else:
                    status_text.value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}'."
                status_text.color = ft.colors.ORANGE_800
                await page.update_async()
                return

            # Déterminer la valeur réelle du téléphone à enregistrer
            tel_to_save = None
            if txt_tel.value:
                # Si le champ affiché contient des étoiles, on réutilise le vrai numéro mémorisé
                if "*" in txt_tel.value and real_telephone[0]:
                    tel_to_save = real_telephone[0]
                else:
                    tel_to_save = txt_tel.value.strip()

            reg_schema = schemas.UserRegistrationCreate(
                email=email_clean,
                prenom=prenom_clean,
                nom=nom_clean,
                telephone=tel_to_save,
                session_id=session_id
            )
            crud.register_user_to_session(db, reg_schema)

            # Vérifier si l'inscription est en liste principale ou liste d'attente
            regs = crud.get_registrations_by_session(db, session_id)
            if sess and len(regs) > sess.capacity:
                attente_pos = len(regs) - sess.capacity
                status_text.value = f"Atelier complet ({sess.capacity} places). {prenom_clean} est placé(e) en LISTE D'ATTENTE au rang #{attente_pos}."
                status_text.color = ft.colors.ORANGE_800
            else:
                status_text.value = f"Inscription de {prenom_clean} confirmée avec succès !"
                status_text.color = ft.colors.GREEN_600

            # Reset form inputs
            txt_email.value = ""
            txt_prenom.value = ""
            txt_nom.value = ""
            txt_tel.value = ""
            dd_session.value = None
            real_telephone[0] = None
        except Exception as ex:
            status_text.value = f"Erreur lors de l'inscription : {ex}"
            status_text.color = ft.colors.RED
        finally:
            db.close()

        await load_data()
        await page.update_async()
        await page.pubsub.send_others_async("refresh")

    btn_submit = ft.ElevatedButton(
        text="S'inscrire",
        icon=ft.icons.APP_REGISTRATION,
        on_click=submit_click,
        color=ft.colors.WHITE,
        bgcolor=ft.colors.BLUE_800,
        height=45,
    )

    admin_link = ft.Text(
        "admin",
        size=12,
        color=ft.colors.GREY_600,
        style=ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE),
    )

    async def toggle_admin(e):
        if not is_admin[0]:
            entered_pwd = (txt_email.value or "").strip()
            # Mot de passe lu depuis le champ Email (ADMIN_PASSWORD ou API_KEY)
            valid_passwords = {
                p for p in [
                    os.getenv("ADMIN_PASSWORD"),
                    os.getenv("API_KEY"),
                ] if p
            }
            if entered_pwd and entered_pwd in valid_passwords:
                is_admin[0] = True
                txt_email.value = ""
                admin_link.value = "admin (actif)"
                admin_link.color = ft.colors.BLUE_900
                admin_link.weight = ft.FontWeight.BOLD
                admin_link.style = ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE)
                status_text.value = "Mode administrateur activé."
                status_text.color = ft.colors.BLUE_800
                # Forcer la reconstruction des colonnes et tables
                main_tables.clear()
                wait_tables.clear()
                tabs_control.tabs.clear()
                await load_data()
                await page.update_async()
            else:
                status_text.value = "Mot de passe administrateur incorrect."
                status_text.color = ft.colors.RED
                await page.update_async()
        else:
            is_admin[0] = False
            admin_link.value = "admin"
            admin_link.color = ft.colors.GREY_600
            admin_link.weight = ft.FontWeight.NORMAL
            admin_link.style = ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE)
            status_text.value = "Mode administrateur désactivé."
            status_text.color = ft.colors.GREY_700
            # Forcer la reconstruction des colonnes et tables
            main_tables.clear()
            wait_tables.clear()
            tabs_control.tabs.clear()
            await load_data()
            await page.update_async()

    btn_admin = ft.TextButton(
        content=admin_link,
        tooltip="Cliquer pour basculer en mode administrateur",
        on_click=toggle_admin,
    )

    actions_row = ft.Row(
        controls=[btn_submit, btn_admin],
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
    )

    await load_data()

    # En-tête avec titre "Atelier Blanc" et sous-titre "Modèle vivant"
    header_section = ft.Column([
        ft.Row([
            ft.Icon(ft.icons.PALETTE, size=38, color=ft.colors.BLUE_900),
            ft.Text("Atelier Blanc", theme_style=ft.TextThemeStyle.HEADLINE_LARGE, weight=ft.FontWeight.BOLD, color=ft.colors.BLUE_900),
        ], alignment=ft.MainAxisAlignment.START, spacing=12),
        ft.Text("Modèle vivant", theme_style=ft.TextThemeStyle.TITLE_LARGE, italic=True, color=ft.colors.GREY_800),
    ], spacing=4)

    # Formulaire d'inscription : Email -> Prénom -> Nom -> Téléphone -> Session
    form_section = ft.Column([
        ft.Text("Formulaire d'inscription", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
        txt_email,
        txt_prenom,
        txt_nom,
        txt_tel,
        dd_session,
        actions_row,
        status_text,
    ], spacing=12)

    # Liste des inscrits par atelier
    tables_section = ft.Column([
        ft.Text("Inscrits par Atelier", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
        tabs_control
    ], spacing=12)

    await page.add_async(
        ft.Column([
            header_section,
            ft.Divider(color=ft.colors.BLUE_200, thickness=2),
            form_section,
            ft.Divider(),
            tables_section,
        ], spacing=15)
    )

    # Synchronisation temps réel multi-clients
    async def on_broadcast(message):
        if message == "refresh":
            await load_data()
            await page.update_async()

    await page.pubsub.subscribe_async(on_broadcast)
