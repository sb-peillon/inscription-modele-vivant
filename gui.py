import flet as ft
from database import SessionLocal
import crud
import schemas

SESSIONS = [
    "Samedi 14h-17h - Pose courte",
    "Samedi 17h-20h - Pose longue",
    "Dimanche 10h-13h - Portrait",
]

async def flet_main(page: ft.Page):
    page.title = "Inscription - Modèle Vivant"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 20
    page.scroll = ft.ScrollMode.AUTO

    # Champs du formulaire
    txt_nom = ft.TextField(label="Nom *", width=350)
    txt_prenom = ft.TextField(label="Prénom *", width=350)
    txt_email = ft.TextField(label="Adresse Email *", width=350)
    txt_tel = ft.TextField(label="Téléphone", width=350)
    dd_atelier = ft.Dropdown(
        label="Session d'atelier *",
        width=350,
        options=[ft.dropdown.Option(s) for s in SESSIONS],
        value=SESSIONS[0]
    )

    # Zone de message / feedback
    status_text = ft.Text(value="", color=ft.colors.GREEN_600, weight=ft.FontWeight.BOLD)

    # Dictionnaires pour stocker les tables et onglets par session
    tables = {}
    tabs_list = []

    def create_table():
        return ft.DataTable(
            columns=[
                ft.DataColumn(ft.Text("ID")),
                ft.DataColumn(ft.Text("Nom")),
                ft.DataColumn(ft.Text("Prénom")),
                ft.DataColumn(ft.Text("Email")),
                ft.DataColumn(ft.Text("Téléphone")),
                ft.DataColumn(ft.Text("Action")),
            ],
            rows=[]
        )

    for session in SESSIONS:
        tbl = create_table()
        tables[session] = tbl
        tabs_list.append(
            ft.Tab(
                text=session,
                content=ft.Container(
                    content=ft.Column([tbl], scroll=ft.ScrollMode.AUTO, height=280),
                    padding=10
                )
            )
        )

    tabs_control = ft.Tabs(
        selected_index=0,
        animation_duration=300,
        tabs=tabs_list,
        expand=1
    )

    async def load_data():
        # Reinitialiser les lignes de chaque table
        for tbl in tables.values():
            tbl.rows.clear()

        db = SessionLocal()
        try:
            registrations = crud.get_registrations(db)
            session_counts = {s: 0 for s in SESSIONS}

            for reg in registrations:
                reg_id = reg.id
                reg_session = reg.atelier_date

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

                row = ft.DataRow(
                    cells=[
                        ft.DataCell(ft.Text(str(reg.id))),
                        ft.DataCell(ft.Text(reg.nom)),
                        ft.DataCell(ft.Text(reg.prenom)),
                        ft.DataCell(ft.Text(reg.email)),
                        ft.DataCell(ft.Text(reg.telephone or "-")),
                        ft.DataCell(
                            ft.IconButton(
                                icon=ft.icons.DELETE,
                                icon_color=ft.colors.RED_400,
                                tooltip="Supprimer",
                                on_click=make_delete_handler(reg_id)
                            )
                        ),
                    ]
                )

                if reg_session in tables:
                    tables[reg_session].rows.append(row)
                    session_counts[reg_session] += 1

            # Mettre à jour les titres d'onglets avec le nombre d'inscrits
            for i, session in enumerate(SESSIONS):
                count = session_counts[session]
                tabs_control.tabs[i].text = f"{session} ({count})"

        finally:
            db.close()

    async def submit_click(e):
        if not txt_nom.value or not txt_prenom.value or not txt_email.value:
            status_text.value = "Veuillez remplir tous les champs obligatoires (*)."
            status_text.color = ft.colors.RED
            await page.update_async()
            return

        db = SessionLocal()
        try:
            reg_schema = schemas.RegistrationCreate(
                nom=txt_nom.value.strip(),
                prenom=txt_prenom.value.strip(),
                email=txt_email.value.strip(),
                telephone=txt_tel.value.strip() if txt_tel.value else None,
                atelier_date=dd_atelier.value
            )
            crud.create_registration(db, reg_schema)
            status_text.value = f"Inscription de {txt_prenom.value} pour '{dd_atelier.value}' enregistrée avec succès !"
            status_text.color = ft.colors.GREEN_600

            # Re-initialiser les champs de saisie
            txt_nom.value = ""
            txt_prenom.value = ""
            txt_email.value = ""
            txt_tel.value = ""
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
        bgcolor=ft.colors.BLUE,
    )

    await load_data()

    await page.add_async(
        ft.Column([
            ft.Row([
                ft.Icon(ft.icons.BRUSH, size=32, color=ft.colors.BLUE_700),
                ft.Text("Gestion des Inscriptions - Modèle Vivant", theme_style=ft.TextThemeStyle.HEADLINE_MEDIUM, weight=ft.FontWeight.BOLD),
            ], alignment=ft.MainAxisAlignment.START),
            ft.Divider(),
            ft.Text("Formulaire d'inscription", theme_style=ft.TextThemeStyle.TITLE_LARGE),
            txt_nom,
            txt_prenom,
            txt_email,
            txt_tel,
            dd_atelier,
            btn_submit,
            status_text,
            ft.Divider(),
            ft.Text("Inscrits par Atelier", theme_style=ft.TextThemeStyle.TITLE_LARGE),
            tabs_control
        ], spacing=15)
    )
