import flet as ft
from database import SessionLocal
import crud
import schemas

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
    page.padding = 20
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

    tabs_control = ft.Tabs(
        selected_index=0,
        animation_duration=200,
        tabs=[],
        expand=1
    )

    def create_table(is_waitlist=False):
        return ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("Rang" if is_waitlist else "N°")),
                ft.DataColumn(ft.Text("Nom")),
                ft.DataColumn(ft.Text("Prénom")),
                ft.DataColumn(ft.Text("Date inscription")),
                ft.DataColumn(ft.Text("Action")),
            ],
            rows=[]
        )

    async def load_data():
        db = SessionLocal()
        try:
            sessions = crud.get_sessions(db)
            
            # Update dropdown options if needed
            dd_options = [ft.dropdown.Option(key=str(s.id), text=f"{s.atelier} (Capacité : {s.capacity} places)") for s in sessions]
            dd_session.options = dd_options
            if sessions and (not dd_session.value or not any(opt.key == dd_session.value for opt in dd_options)):
                dd_session.value = str(sessions[0].id)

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
                        tbl_wait
                    ], visible=False, spacing=10)
                    wait_containers[sess.id] = wait_box

                    tab_content = ft.Container(
                        content=ft.Column([
                            ft.Row([
                                ft.Icon(ft.icons.CHECK_CIRCLE, color=ft.colors.GREEN_700, size=20),
                                ft.Text("Inscrits confirmés (Places principales)", weight=ft.FontWeight.BOLD, size=16, color=ft.colors.GREEN_900),
                            ], spacing=8),
                            tbl_main,
                            ft.Divider(height=20),
                            wait_box
                        ], scroll=ft.ScrollMode.AUTO, height=320),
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
                    return delete_click

                # 1. Remplissage des inscrits confirmés (sans email ni téléphone)
                for idx, reg in enumerate(main_regs, start=1):
                    user = reg.user
                    date_str = reg.created_at.strftime("%d/%m %H:%M") if reg.created_at else "-"
                    row = ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(f"#{idx}")),
                            ft.DataCell(ft.Text(user.nom if user else "-")),
                            ft.DataCell(ft.Text(user.prenom if user else "-")),
                            ft.DataCell(ft.Text(date_str)),
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.icons.DELETE,
                                    icon_color=ft.colors.RED_400,
                                    tooltip="Supprimer l'inscription",
                                    on_click=make_delete_handler(reg.id)
                                )
                            ),
                        ]
                    )
                    main_tables[sess.id].rows.append(row)

                # 2. Remplissage de la liste d'attente (sans email ni téléphone)
                for idx, reg in enumerate(wait_regs, start=1):
                    user = reg.user
                    date_str = reg.created_at.strftime("%d/%m %H:%M") if reg.created_at else "-"
                    row = ft.DataRow(
                        cells=[
                            ft.DataCell(ft.Text(f"Attente #{idx}", color=ft.colors.ORANGE_800, weight=ft.FontWeight.BOLD)),
                            ft.DataCell(ft.Text(user.nom if user else "-")),
                            ft.DataCell(ft.Text(user.prenom if user else "-")),
                            ft.DataCell(ft.Text(date_str)),
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.icons.DELETE,
                                    icon_color=ft.colors.RED_400,
                                    tooltip="Supprimer de la liste d'attente",
                                    on_click=make_delete_handler(reg.id)
                                )
                            ),
                        ]
                    )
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
        if not txt_email.value or not txt_prenom.value or not txt_nom.value or not dd_session.value:
            status_text.value = "Veuillez remplir tous les champs obligatoires (*)."
            status_text.color = ft.colors.RED
            await page.update_async()
            return

        db = SessionLocal()
        try:
            session_id = int(dd_session.value)
            
            # Déterminer la valeur réelle du téléphone à enregistrer
            tel_to_save = None
            if txt_tel.value:
                # Si le champ affiché contient des étoiles, on réutilise le vrai numéro mémorisé
                if "*" in txt_tel.value and real_telephone[0]:
                    tel_to_save = real_telephone[0]
                else:
                    tel_to_save = txt_tel.value.strip()

            reg_schema = schemas.UserRegistrationCreate(
                email=txt_email.value.strip().lower(),
                prenom=txt_prenom.value.strip(),
                nom=txt_nom.value.strip(),
                telephone=tel_to_save,
                session_id=session_id
            )
            crud.register_user_to_session(db, reg_schema)

            # Vérifier si l'inscription est en liste principale ou liste d'attente
            sess = crud.get_session_by_id(db, session_id)
            regs = crud.get_registrations_by_session(db, session_id)
            if sess and len(regs) > sess.capacity:
                attente_pos = len(regs) - sess.capacity
                status_text.value = f"Atelier complet ({sess.capacity} places). {txt_prenom.value} est placé(e) en LISTE D'ATTENTE au rang #{attente_pos}."
                status_text.color = ft.colors.ORANGE_800
            else:
                status_text.value = f"Inscription de {txt_prenom.value} confirmée avec succès !"
                status_text.color = ft.colors.GREEN_600

            # Reset form inputs
            txt_email.value = ""
            txt_prenom.value = ""
            txt_nom.value = ""
            txt_tel.value = ""
            real_telephone[0] = None
        except Exception as ex:
            status_text.value = f"Erreur lors de l'inscription : {ex}"
            status_text.color = ft.colors.RED
        finally:
            db.close()

        await load_data()
        await page.update_async()

    btn_submit = ft.ElevatedButton(
        text="S'inscrire",
        icon=ft.icons.APP_REGISTRATION,
        on_click=submit_click,
        color=ft.colors.WHITE,
        bgcolor=ft.colors.BLUE_800,
        height=45,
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
        btn_submit,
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
