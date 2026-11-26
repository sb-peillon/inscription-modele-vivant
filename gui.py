import os
import time
import asyncio
import logging
import weakref
from pathlib import Path
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo
import flet as ft
from database import SessionLocal
import crud
import schemas
import models
from typing import Optional
from mail_notification import send_mail_async
from security import (
    security_logger,
    admin_login_attempts,
    MAX_FAILED_ATTEMPTS,
    LOCKOUT_DURATION,
)

logger = logging.getLogger(__name__)

NEW_SESSION_KEY = "<Nouvelle>"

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

def is_session_not_past(s) -> bool:
    """
    Vérifie si une session n'est pas encore passée par rapport à la date du jour à minuit (fuseau local).
    Une session sans date définie est conservée.
    """
    if not s.date:
        return True
    try:
        tz_name = os.getenv("APP_TIMEZONE") or os.getenv("TIMEZONE") or "Europe/Paris"
        tz = ZoneInfo(tz_name)
        today = datetime.now(tz).date()
        if s.date.tzinfo is not None:
            sess_date = s.date.astimezone(tz).date()
        else:
            sess_date = s.date.date()
    except Exception:
        today = datetime.now().date()
        sess_date = s.date.date()
    return sess_date >= today

def myupdate(page: ft.Page):
    try:
        page.update() 
    except Exception as e:
        print(f"page.update() : {e}")

async def flet_main(page: ft.Page):
    loop = asyncio.get_running_loop()
    page._dialogs._parent = weakref.ref(page)
    page._overlay._parent = weakref.ref(page)
    page.title = "Atelier Blanc - Modèle vivant"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 12
    page.scroll = ft.ScrollMode.AUTO

    ip = page.client_ip or "127.0.0.1"
    security_logger.info(f"[CONNEXION] Client connecté : (IP: {ip} - session {page.session.id})")

    # Définir la langue principale de la page en français
    page.locale_string = "fr_FR"
    
    # Paramétrage de la langue
    page.locale_configuration = ft.LocaleConfiguration(
        supported_locales=[
            ft.Locale("fr", "FR"),  # Ajoute le français à la liste des langues supportées
        ],
        current_locale=ft.Locale("fr", "FR")  # Force l'affichage immédiat en français
    )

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
        options=[],
        filled=True,
        bgcolor=ft.Colors.GREY_200,
    )

    # Message feedback
    status_text = ft.Text(value="", color=ft.Colors.GREEN_700, weight=ft.FontWeight.BOLD)

    # Suivi de l'email auto-complété
    autocompleted_email = [None]

    # Auto-complétion dès que l'adresse email est saisie ou modifiée
    # TODO must not access database inside
    def on_email_changed(e):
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
                    status_text.color = ft.Colors.BLUE_700
                    autocompleted_email[0] = email_val
                    myupdate(page)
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
                        myupdate(page)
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
                myupdate(page)

    txt_email.on_change = on_email_changed
    txt_email.on_submit = on_email_changed

    # Dictionnaires pour stocker les tables principales et d'attente par session_id
    main_tables = {}
    wait_tables = {}
    wait_containers = {}
    tab_scroll_cols = {}

    # État booléen du mode administrateur
    is_admin = [False]

    def on_tabs_changed(e):
        try:
            # for the python server to know the current tab
            # and thus to not change the current tab when a load_data() refreshes the display
            tabs_control.selected_index = int(e.data)
        except (ValueError, TypeError):
            pass

    tab_bar = ft.TabBar(
        scrollable=True,
        tabs=[]
    )
    tab_bar_view = ft.TabBarView(
        controls=[],
        expand=True
    )
    tabs_control = ft.Tabs(
        length=0,
        selected_index=0,
        animation_duration=200,
        height=480,
        on_change=on_tabs_changed, # for the python server to know the current tab
        content=ft.Column(
            controls=[
                tab_bar,
                tab_bar_view,
            ],
            expand=True
        )
    )

    def create_table(is_waitlist=False):
        cols = [
            ft.DataColumn(ft.Text("Rang" if is_waitlist else "N°")),
            ft.DataColumn(ft.Text("Prénom")),
            ft.DataColumn(ft.Text("Nom")),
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

    async def load_data(selected_session_id: Optional[int] = None, highlight_reg_id: Optional[int] = None):
        """
        Load data from database
        Update content of Flet widgets from database (also reallocate for table contents)
        """
        txt_email.on_change = None # to prevent a deadlock
        db = SessionLocal()
        try:
            # Read all atelier sessions and keep only non-past ones
            all_sessions = crud.get_sessions(db)
            sessions = [s for s in all_sessions if is_session_not_past(s)]
            
            # Update user dropdown menu content
            dd_options = []
            for s in sessions:
                date_lbl = f" - {s.date.strftime('%d/%m/%Y')}" if s.date else ""
                dd_options.append(
                    ft.dropdown.Option(
                        key=str(s.id),
                        text=f"{s.atelier}{date_lbl}  ({s.capacity} places)"
                    )
                )
            dd_session.options = dd_options
            if dd_session.value and not any(opt.key == dd_session.value for opt in dd_options):
                dd_session.value = None

            # Update admin sessions dropdown (de la plus récente à la plus ancienne, avec '<Nouvelle>' en tête)
            def session_recency_key(s):
                d = s.date if s.date else (s.created_at or datetime.min)
                if d.tzinfo:
                    d = d.replace(tzinfo=None)
                return (d, s.id)

            sorted_sessions = sorted(sessions, key=session_recency_key, reverse=True)
            admin_opts = [ft.dropdown.Option(key=NEW_SESSION_KEY, text=NEW_SESSION_KEY)]
            for s in sorted_sessions:
                date_lbl = f" - {s.date.strftime('%d/%m/%Y')}" if s.date else ""
                admin_opts.append(ft.dropdown.Option(key=str(s.id), text=f"{s.atelier}{date_lbl}"))
            dd_admin_sessions.options = admin_opts

            # Fill in other widgets according to session content
            if dd_admin_sessions.value and not any(opt.key == dd_admin_sessions.value for opt in admin_opts):
                dd_admin_sessions.value = NEW_SESSION_KEY
                txt_admin_atelier.value = ""
                txt_admin_date.value = ""
                txt_admin_capacity.value = "10"
                btn_admin_delete.disabled = True
                btn_admin_save.content = "Créer"
            elif dd_admin_sessions.value and dd_admin_sessions.value != NEW_SESSION_KEY:
                curr_sess = next((s for s in sessions if str(s.id) == dd_admin_sessions.value), None)
                if curr_sess:
                    txt_admin_atelier.value = curr_sess.atelier or ""
                    txt_admin_date.value = curr_sess.date.strftime("%d/%m/%Y") if curr_sess.date else ""
                    txt_admin_capacity.value = str(curr_sess.capacity) if curr_sess.capacity is not None else "10"
                    btn_admin_delete.disabled = False
                    btn_admin_save.content = "Sauver"

            # Rebuild tabs with user registrations if session list changed
            existing_tabs_keys = list(main_tables.keys())
            current_session_ids = [s.id for s in sessions]

            if set(existing_tabs_keys) != set(current_session_ids):
                main_tables.clear()
                wait_tables.clear()
                wait_containers.clear()
                tab_scroll_cols.clear()
                tab_bar.tabs.clear()
                tab_bar_view.controls.clear()

                for sess in sessions:
                    tbl_main = create_table(is_waitlist=False)
                    tbl_wait = create_table(is_waitlist=True)
                    main_tables[sess.id] = tbl_main
                    wait_tables[sess.id] = tbl_wait

                    wait_box = ft.Column([
                        ft.Row([
                            ft.Icon(ft.Icons.HOURGLASS_TOP, color=ft.Colors.ORANGE_800, size=20),
                            ft.Text("Liste d'attente", weight=ft.FontWeight.BOLD, size=16, color=ft.Colors.ORANGE_900),
                        ], spacing=8),
                        ft.Row([tbl_wait], scroll=ft.ScrollMode.AUTO)
                    ], visible=False, spacing=10)
                    wait_containers[sess.id] = wait_box

                    tab_scroll_col = ft.Column([
                        ft.Row([
                            ft.Icon(ft.Icons.CHECK_CIRCLE, color=ft.Colors.GREEN_700, size=20),
                            ft.Text("Inscrits confirmés (Places principales)", weight=ft.FontWeight.BOLD, size=16, color=ft.Colors.GREEN_900),
                        ], spacing=8),
                        ft.Row([tbl_main], scroll=ft.ScrollMode.AUTO),
                        ft.Divider(height=20),
                        wait_box
                    ], scroll=ft.ScrollMode.AUTO)
                    tab_scroll_cols[sess.id] = tab_scroll_col

                    tab_content = ft.Container(
                        content=tab_scroll_col,
                        padding=10
                    )

                    tab_text = f"{sess.atelier}"
                    if sess.date:
                        tab_text += f"\n{sess.date.strftime('%d/%m/%Y')}"
                    tab_bar.tabs.append(
                        ft.Tab(
                            label=tab_text,
                        )
                    )
                    tab_bar_view.controls.append(tab_content)

                tabs_control.length = len(sessions)
                if tabs_control.selected_index is None or tabs_control.selected_index >= len(sessions):
                    tabs_control.selected_index = max(0, len(sessions) - 1)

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

                def on_make_delete_handler(r_id):
                    async def delete_click(e):
                        db_del = SessionLocal()
                        try:
                            crud.delete_registration(db_del, r_id)
                            status_text.value = f"Inscription #{r_id} supprimée avec succès."
                            status_text.color = ft.Colors.ORANGE_700
                        finally:
                            db_del.close()
                        await load_data()
                        myupdate(page)
                        page.pubsub.send_others("refresh")
                    return delete_click

                # 1. Remplissage des inscrits confirmés (email et téléphone affichés en mode admin uniquement)
                for idx, reg in enumerate(main_regs, start=1):
                    user = reg.user
                    date_str = format_local_datetime(reg.created_at)
                    is_hl = (highlight_reg_id is not None and reg.id == highlight_reg_id)
                    hl_color = ft.Colors.GREEN_100 if is_hl else None
                    hl_weight = ft.FontWeight.BOLD if is_hl else ft.FontWeight.NORMAL
                    hl_text_color = ft.Colors.GREEN_900 if is_hl else None

                    cells = [
                        ft.DataCell(ft.Text(f"#{idx}", weight=hl_weight, color=hl_text_color)),
                        ft.DataCell(ft.Text(user.prenom if user else "-", weight=hl_weight, color=hl_text_color)),
                        ft.DataCell(ft.Text(user.nom if user else "-", weight=hl_weight, color=hl_text_color)),
                    ]
                    if is_admin[0]:
                        cells.append(ft.DataCell(ft.Text(user.email if user else "-")))
                        cells.append(ft.DataCell(ft.Text(user.telephone or "-")))
                    cells.append(ft.DataCell(ft.Text(date_str, weight=hl_weight, color=hl_text_color)))
                    if is_admin[0]:
                        cells.append(
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.Icons.DELETE,
                                    icon_color=ft.Colors.RED_400,
                                    tooltip="Supprimer l'inscription",
                                    on_long_press=on_make_delete_handler(reg.id)
                                )
                    )
                        )
                    row = ft.DataRow(cells=cells, color=hl_color)
                    main_tables[sess.id].rows.append(row)

                # 2. Remplissage de la liste d'attente (email et téléphone affichés en mode admin uniquement)
                for idx, reg in enumerate(wait_regs, start=1):
                    user = reg.user
                    date_str = format_local_datetime(reg.created_at)
                    is_hl = (highlight_reg_id is not None and reg.id == highlight_reg_id)
                    hl_color = ft.Colors.AMBER_100 if is_hl else None
                    hl_weight = ft.FontWeight.BOLD if is_hl else ft.FontWeight.NORMAL
                    hl_text_color = ft.Colors.ORANGE_900 if is_hl else None

                    cells = [
                        ft.DataCell(ft.Text(f"Attente #{idx}", color=ft.Colors.ORANGE_900 if is_hl else ft.Colors.ORANGE_800, weight=ft.FontWeight.BOLD)),
                        ft.DataCell(ft.Text(user.prenom if user else "-", weight=hl_weight, color=hl_text_color)),
                        ft.DataCell(ft.Text(user.nom if user else "-", weight=hl_weight, color=hl_text_color)),
                    ]
                    if is_admin[0]:
                        cells.append(ft.DataCell(ft.Text(user.email if user else "-")))
                        cells.append(ft.DataCell(ft.Text(user.telephone or "-")))
                    cells.append(ft.DataCell(ft.Text(date_str, weight=hl_weight, color=hl_text_color)))
                    if is_admin[0]:
                        cells.append(
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.Icons.DELETE,
                                    icon_color=ft.Colors.RED_400,
                                    tooltip="Supprimer de la liste d'attente",
                                    on_long_press=on_make_delete_handler(reg.id)
                                )
                    )
                        )
                    row = ft.DataRow(cells=cells, color=hl_color)
                    wait_tables[sess.id].rows.append(row)

                # Rendre visible ou cacher la section liste d'attente
                wait_containers[sess.id].visible = len(wait_regs) > 0

                # Titre de l'onglet avec résumé et date sous le nom
                date_line = f"\n{sess.date.strftime('%d/%m/%Y')}" if sess.date else ""
                tab_label = f"{sess.atelier} ({len(main_regs)}/{capacity})"
                if wait_regs:
                    tab_label += f" [+ {len(wait_regs)} en attente]"
                tab_label += date_line
                if i < len(tab_bar.tabs):
                    tab_bar.tabs[i].label = tab_label

            # Sélection automatique de l'onglet si une session spécifique est demandée
            if selected_session_id is not None:
                idx = next((i for i, s in enumerate(sessions) if s.id == selected_session_id), None)
                if idx is not None and 0 <= idx < len(sessions):
                    tabs_control.selected_index = idx

        finally:
            db.close()
            txt_email.on_change = on_email_changed


    async def on_submit_click(e): # bouton S'inscrire
        if not txt_email.value or not txt_prenom.value or not txt_nom.value:
            status_text.value = "Veuillez remplir tous les champs obligatoires (*)."
            status_text.color = ft.Colors.RED
            myupdate(page)
            return

        if not dd_session.value:
            status_text.value = "Veuillez sélectionner une session d'atelier (*)."
            status_text.color = ft.Colors.RED
            myupdate(page)
            return

        target_session_id = None
        target_reg_id = None
        target_is_waitlist = False
        is_existing = False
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
                    target_is_waitlist = True
                elif pos:
                    status_text.value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}' (Place confirmée #{pos})."
                    target_is_waitlist = False
                else:
                    status_text.value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}'."
                    target_is_waitlist = False
                status_text.color = ft.Colors.ORANGE_800
                target_session_id = session_id
                target_reg_id = existing_reg.id
                is_existing = True
            else:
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
                new_reg = crud.register_user_to_session(db, reg_schema)

                # Vérifier si l'inscription est en liste principale ou liste d'attente
                regs = crud.get_registrations_by_session(db, session_id)
                if sess and len(regs) > sess.capacity:
                    target_is_waitlist = True
                    attente_pos = len(regs) - sess.capacity
                    status_text.value = f"Atelier complet ({sess.capacity} places). {prenom_clean} est placé(e) en LISTE D'ATTENTE au rang #{attente_pos}."
                    status_text.color = ft.Colors.ORANGE_800
                else:
                    target_is_waitlist = False
                    status_text.value = f"Inscription de {prenom_clean} confirmée avec succès !"
                    status_text.color = ft.Colors.GREEN_600

                target_session_id = session_id
                target_reg_id = new_reg.id if new_reg else None
                is_existing = False

                # Reset form inputs
                txt_email.value = ""
                txt_prenom.value = ""
                txt_nom.value = ""
                txt_tel.value = ""
                dd_session.value = None
                real_telephone[0] = None
                autocompleted_email[0] = None

        except Exception as ex:
            status_text.value = f"Erreur lors de l'inscription : {ex}"
            status_text.color = ft.Colors.RED
        finally:
            db.close()

        await load_data(selected_session_id=target_session_id, highlight_reg_id=target_reg_id)
        myupdate(page)
        if not is_existing and target_session_id is not None:
            page.pubsub.send_others("refresh")

        if target_session_id is not None:
            # Faire défiler la page pour afficher la section des inscrits
            try:
                await page.scroll_to(scroll_key="tables_section", duration=400)
            except Exception:
                try:
                    await page.scroll_to(offset=-1, duration=400)
                except Exception:
                    pass

            # Si l'inscription est en liste d'attente, faire défiler dans l'onglet vers la liste d'attente
            if target_is_waitlist and target_session_id in tab_scroll_cols:
                try:
                    await tab_scroll_cols[target_session_id].scroll_to(offset=-1, duration=300)
                except Exception:
                    pass

    btn_submit = ft.Button(
        "S'inscrire",
        icon=ft.Icons.APP_REGISTRATION,
        on_click=on_submit_click,
        color=ft.Colors.WHITE,
        bgcolor=ft.Colors.BLUE_800,
        height=45,
    )

    admin_link = ft.Text(
        "admin",
        size=12,
        color=ft.Colors.GREY_600,
        style=ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE),
    )

    # --- ADMIN SESSION FORM CONTROLS ---
    dd_admin_sessions = ft.Dropdown(
        label="Sélection de la session",
        hint_text=f"Sélectionnez une session ou '{NEW_SESSION_KEY}'...",
        width=350,
        value=NEW_SESSION_KEY,
        options=[]
    )
    txt_admin_atelier = ft.TextField(
        label="Nom de l'atelier *",
        hint_text="Ex: Pose courte, Pose longue, Portrait...",
        width=350
    )
    txt_admin_capacity = ft.TextField(
        label="Capacité max de l'atelier *",
        value="10",
        width=350,
        keyboard_type=ft.KeyboardType.NUMBER
    )

    # DatePicker pour la saisie de date dans le formulaire admin
    def on_date_picked(e):
        dt_utc = e.control.value  # Reçoit la date UTC
        if dt_utc is not None:
            # Convertit vers le fuseau horaire local de l'utilisateur
            local_date = dt_utc.astimezone().date()
            txt_admin_date.value = local_date.strftime("%d/%m/%Y")
            myupdate(page)

    date_picker = ft.DatePicker(
        on_change=on_date_picked,
        first_date=datetime(2025, 1, 1),
        last_date=datetime(2040, 12, 31),
        confirm_text="Valider",
        cancel_text="Annuler",
        help_text="Sélectionner la date de l'atelier"
    )

    def open_calendar(e):
        if txt_admin_date.value:
            try:
                dt = datetime.strptime(txt_admin_date.value.strip(), "%d/%m/%Y")
                date_picker.value = dt
            except ValueError:
                pass
        if date_picker in page._dialogs.controls:
            page._remove_dialog(date_picker)
        page.show_dialog(date_picker)

    txt_admin_date = ft.TextField(
        label="Date de l'atelier",
        hint_text="JJ/MM/AAAA",
        width=350,
        suffix=ft.IconButton(
            icon=ft.Icons.CALENDAR_MONTH,
            tooltip="Ouvrir le calendrier",
            on_click=open_calendar
        )
    )

    def on_admin_session_changed(e):
        val = dd_admin_sessions.value
        if not val or val == NEW_SESSION_KEY:
            txt_admin_atelier.value = ""
            txt_admin_date.value = ""
            txt_admin_capacity.value = "10"
            date_picker.value = None
            btn_admin_delete.disabled = True
            btn_admin_save.content = "Créer"
        else:
            db = SessionLocal()
            try:
                sess = crud.get_session_by_id(db, int(val))
                if sess:
                    txt_admin_atelier.value = sess.atelier or ""
                    txt_admin_date.value = sess.date.strftime("%d/%m/%Y") if sess.date else ""
                    txt_admin_capacity.value = str(sess.capacity) if sess.capacity is not None else "10"
                    date_picker.value = sess.date if sess.date else None
                    btn_admin_delete.disabled = False
                    btn_admin_save.content = "Sauver"
                else:
                    txt_admin_atelier.value = ""
                    txt_admin_date.value = ""
                    txt_admin_capacity.value = "10"
                    date_picker.value = None
                    btn_admin_delete.disabled = True
                    btn_admin_save.content = "Créer"
            except (ValueError, Exception) as err:
                logger.error(f"Erreur lors de la récupération de la session #{val}: {err}")
                txt_admin_atelier.value = ""
                txt_admin_date.value = ""
                txt_admin_capacity.value = "10"
                date_picker.value = None
                btn_admin_delete.disabled = True
                btn_admin_save.content = "Créer"
            finally:
                db.close()
        myupdate(page)

    dd_admin_sessions.on_select = on_admin_session_changed

    # Dialogue de confirmation pour la suppression de session
    dlg_confirm_content = ft.Text("", size=14)

    def on_cancel_delete(e):
        page.pop_dialog()

    async def on_confirm_delete_session(e):
        page.pop_dialog()
        if not dd_admin_sessions.value or dd_admin_sessions.value == NEW_SESSION_KEY:
            myupdate(page)
            return
        session_id = int(dd_admin_sessions.value)
        db = SessionLocal()
        try:
            sess = crud.get_session_by_id(db, session_id)
            sess_name = sess.atelier if sess else f"#{session_id}"
            crud.delete_notifications_by_session(db, session_id)
            crud.delete_session(db, session_id)
            status_text.value = f"Session '{sess_name}' et toutes ses inscriptions supprimées définitivement."
            status_text.color = ft.Colors.ORANGE_800

            dd_admin_sessions.value = NEW_SESSION_KEY
            txt_admin_atelier.value = ""
            txt_admin_date.value = ""
            txt_admin_capacity.value = "10"
            btn_admin_delete.disabled = True
            btn_admin_save.content = "Créer"
        except Exception as ex:
            status_text.value = f"Erreur lors de la suppression : {ex}"
            status_text.color = ft.Colors.RED
        finally:
            db.close()

        await load_data()
        myupdate(page)
        page.pubsub.send_others("refresh")

    dlg_confirm_delete = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=ft.Colors.RED_700, size=28),
            ft.Text("Supprimer la session", weight=ft.FontWeight.BOLD),
        ], spacing=10),
        content=dlg_confirm_content,
        actions=[
            ft.TextButton("Annuler", on_click=on_cancel_delete),
            ft.Button(
                "Supprimer définitivement",
                color=ft.Colors.WHITE,
                bgcolor=ft.Colors.RED_700,
                on_click=on_confirm_delete_session,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    async def on_admin_save_click(e):
        atelier_val = (txt_admin_atelier.value or "").strip()
        if not atelier_val:
            status_text.value = "Veuillez renseigner le nom de l'atelier (*)."
            status_text.color = ft.Colors.RED
            myupdate(page)
            return

        cap_str = (txt_admin_capacity.value or "").strip()
        try:
            capacity_val = int(cap_str)
            if capacity_val <= 0:
                raise ValueError()
        except ValueError:
            status_text.value = "La capacité max doit être un nombre entier positif supérieur à 0."
            status_text.color = ft.Colors.RED
            myupdate(page)
            return

        date_val = None
        date_str = (txt_admin_date.value or "").strip()
        if date_str:
            try:
                date_val = datetime.strptime(date_str, "%d/%m/%Y")
            except ValueError:
                status_text.value = "Format de date invalide. Utilisez le calendrier ou le format JJ/MM/AAAA."
                status_text.color = ft.Colors.RED
                myupdate(page)
                return

        created_session_id = None
        db = SessionLocal()
        try:
            target_session_id = None
            if not dd_admin_sessions.value or dd_admin_sessions.value == NEW_SESSION_KEY:
                # Création d'une nouvelle session
                new_sess = crud.create_session(
                    db,
                    schemas.SessionCreate(
                        atelier=atelier_val,
                        date=date_val,
                        capacity=capacity_val
                    )
                )
                target_session_id = new_sess.id
                created_session_id = new_sess.id
                status_text.value = f"Nouvelle session '{atelier_val}' ajoutée avec succès !"
                status_text.color = ft.Colors.GREEN_700
                txt_admin_atelier.value = ""
                txt_admin_date.value = ""
                txt_admin_capacity.value = "10"
                dd_admin_sessions.value = NEW_SESSION_KEY
                btn_admin_delete.disabled = True
                btn_admin_save.content = "Créer"
            else:
                # Mise à jour d'une session existante
                session_id = int(dd_admin_sessions.value)
                updated = crud.update_session(
                    db,
                    session_id=session_id,
                    atelier=atelier_val,
                    date=date_val,
                    capacity=capacity_val
                )
                if updated:
                    target_session_id = session_id
                    status_text.value = f"Session '{atelier_val}' mise à jour avec succès !"
                    status_text.color = ft.Colors.GREEN_700
                else:
                    status_text.value = "Session introuvable pour la mise à jour."
                    status_text.color = ft.Colors.RED

            if target_session_id:
                crud.create_notifications_for_session(db, target_session_id)
        except Exception as ex:
            status_text.value = f"Erreur : {ex}"
            status_text.color = ft.Colors.RED
        finally:
            db.close()

        await load_data(selected_session_id=created_session_id)
        myupdate(page)
        page.pubsub.send_others("refresh")

        if created_session_id is not None:
            try:
                await page.scroll_to(scroll_key="tables_section", duration=400)
            except Exception:
                try:
                    await page.scroll_to(offset=-1, duration=400)
                except Exception:
                    pass

    def on_admin_delete_click(e):
        if not dd_admin_sessions.value or dd_admin_sessions.value == NEW_SESSION_KEY:
            status_text.value = "Veuillez sélectionner une session existante à supprimer."
            status_text.color = ft.Colors.RED
            myupdate(page)
            return

        session_id = int(dd_admin_sessions.value)
        db = SessionLocal()
        try:
            sess = crud.get_session_by_id(db, session_id)
            if not sess:
                status_text.value = "Session introuvable."
                status_text.color = ft.Colors.RED
                myupdate(page)
                return

            regs = crud.get_registrations_by_session(db, session_id)
            nb_regs = len(regs)

            dlg_confirm_content.value = (
                f"Attention : la suppression de la session '{sess.atelier}' "
                f"effacera aussi définitivement la liste des personnes inscrites ({nb_regs} inscrit(s)).\n\n"
                f"Êtes-vous sûr de vouloir supprimer définitivement cette session ?"
            )
            if dlg_confirm_delete in page._dialogs.controls:
                page._remove_dialog(dlg_confirm_delete)
            page.show_dialog(dlg_confirm_delete)
        finally:
            db.close()

    btn_admin_save = ft.Button(
        "Créer",
        icon=ft.Icons.SAVE,
        color=ft.Colors.WHITE,
        bgcolor=ft.Colors.BLUE_800,
        height=45,
        on_click=on_admin_save_click,
    )

    # Dialogue de confirmation pour l'envoi des notifications
    dlg_notify_content = ft.Text("", size=14)

    def on_cancel_notify(e):
        page.pop_dialog()

    def confirm_send_notifications(e):
        page.pop_dialog()
        db = SessionLocal()
        try:
            notifs = crud.get_pending_or_failed_notifications(db)
            mail_tasks = []
            for n in notifs:
                if n.user and n.user.email and n.session:
                    mail_tasks.append({
                        "notif_id": n.id,
                        "to_email": n.user.email,
                        "prenom": n.user.prenom or "",
                        "nom": n.user.nom or "",
                        "atelier": n.session.atelier or "Atelier de modèle vivant",
                        "date_str": n.session.date.strftime("%d/%m/%Y") if n.session.date else "Date à préciser",
                        "capacity": n.session.capacity or 10,
                    })
        finally:
            db.close()

        if not mail_tasks:
            status_text.value = "Aucune notification valide à envoyer."
            status_text.color = ft.Colors.BLUE_700
            myupdate(page)
            return

        total_to_send = len(mail_tasks)
        status_text.value = f"Envoi des notifications en cours (0/{total_to_send})..."
        status_text.color = ft.Colors.BLUE_700
        btn_admin_notify.disabled = True
        myupdate(page)

        sent_count = [0]
        success_count = [0]
        failed_count = [0]

        def on_mail_sent(mail_id: int, status: bool, error=None):
            # 1. Mise à jour de la base de données
            db_cb = SessionLocal()
            try:
                now_utc = datetime.now(timezone.utc) if status else None
                new_status = "sent" if status else "failed"
                crud.update_notification(
                    db_cb,
                    notification_id=int(mail_id),
                    status=new_status,
                    sent_at=now_utc
                )
            except Exception as ex:
                logger.error(f"Erreur mise à jour notification #{mail_id}: {ex}")
            finally:
                db_cb.close()

            # 2. Comptage
            sent_count[0] += 1
            if status:
                success_count[0] += 1
            else:
                failed_count[0] += 1

            # 3. Notification en temps réel sur l'interface Flet
            def update_ui():
                try:
                    if sent_count[0] < total_to_send:
                        status_text.value = (
                            f"Envoi des notifications en cours ({sent_count[0]}/{total_to_send})..."
                        )
                        status_text.color = ft.Colors.BLUE_700
                    else:
                        btn_admin_notify.disabled = False
                        if failed_count[0] == 0:
                            status_text.value = (
                                f"Envoi des notifications terminé : {success_count[0]} e-mail(s) envoyé(s) avec succès !"
                            )
                            status_text.color = ft.Colors.GREEN_700
                        else:
                            status_text.value = (
                                f"Envoi des notifications terminé : {success_count[0]} envoyé(s), {failed_count[0]} échec(s)."
                            )
                            status_text.color = ft.Colors.ORANGE_800
                    myupdate(page)
                except Exception:
                    pass

            loop.call_soon_threadsafe(update_ui)

        site_url = os.getenv("SITE_URL") or os.getenv("APP_URL") or "https://atelierblanclannion.com"
        inscription_email = os.getenv("INSCRIPTION_EMAIL") or "inscription@atelierblanclannion.com"
        unsubscribe = os.getenv("SMTP_UNSUBSCRIBE") or f"mailto:{inscription_email}"

        for task in mail_tasks:
            recipient_name = f"{task['prenom']} {task['nom']}".strip()
            subject = f"Atelier Blanc - Modèle vivant - Session {task['atelier']}"
            text_content = (
                f"Bonjour {recipient_name},\n\n"
                f"Une session d'atelier de modèle vivant a été programmée :\n"
                f" - Atelier : {task['atelier']}\n"
                f" - Date de l'atelier : {task['date_str']}\n"
                f" - Capacité : {task['capacity']} places\n\n"
                f"Pour vous inscrire, rendez-vous dès maintenant sur le site web :\n"
                f"{site_url}\n"
                f"(ou par e-mail : {inscription_email})\n\n"
                f"Cordialement,\n"
                f"L'équipe Atelier Blanc - Modèle Vivant\n\n"
                f"Cet e-mail a été envoyé par l'Atelier Blanc.\n"
                f"Pour ne plus recevoir nos e-mails : {unsubscribe}\n"
            )
            html_content = (
                "<!DOCTYPE html>\n"
                "<html lang='fr'>\n"
                "<head><meta charset='utf-8'></head>\n"
                "<body style='font-family: Arial, sans-serif; color: #333; line-height: 1.6; margin: 0; padding: 20px;'>\n"
                "  <div style='max-width: 600px; margin: 0 auto; background: #ffffff; border: 1px solid #e0e0e0; "
                "border-radius: 8px; overflow: hidden; box-shadow: 0 2px 4px rgba(0,0,0,0.05);'>\n"
                "    <div style='background-color: #2c3e50; color: #ffffff; padding: 18px 24px;'>\n"
                "      <h2 style='margin: 0; font-size: 20px;'>Atelier Blanc - Modèle Vivant</h2>\n"
                "    </div>\n"
                "    <div style='padding: 24px;'>\n"
                f"      <h3 style='color: #2c3e50; margin-top: 0;'>Nouvelle session d'atelier</h3>\n"
                f"      <p>Bonjour {recipient_name},</p>\n"
                "      <p>Une session d'atelier de modèle vivant a été programmée :</p>\n"
                "      <div style='background-color: #e8f5e9; border-left: 4px solid #4caf50; padding: 12px 16px; margin: 20px 0;'>\n"
                f"        <p style='margin: 4px 0; color: #388e3c;'><strong>Atelier :</strong> {task['atelier']}</p>\n" # color: #2e7d32
                f"        <p style='margin: 4px 0; color: #388e3c;'><strong>Date de l'atelier :</strong> {task['date_str']}</p>\n"
                f"        <p style='margin: 4px 0; color: #388e3c;'><strong>Capacité :</strong> {task['capacity']} places</p>\n"
                "      </div>\n"
                "      <div style='text-align: center; margin: 25px 0;'>\n"
                f"        <a href='{site_url}' style='background-color: #2c3e50; color: #ffffff; padding: 12px 24px; text-decoration: none; border-radius: 4px; font-weight: bold; display: inline-block;'>S'inscrire à l'atelier</a>\n"
                "      </div>\n"
                f"      <p style='font-size: 13px; color: #555;'>Lien direct d'inscription : <a href='{site_url}' style='color: #007bff;'>{site_url}</a><br>Email : <a href='mailto:{inscription_email}' style='color: #007bff;'>{inscription_email}</a></p>\n"
                "      <p style='margin-bottom: 0;'>Cordialement,<br><em>L'équipe Atelier Blanc</em></p>\n"
                "    </div>\n"
                "  </div>\n"
                "  <div style='background-color: #f8f9fa; padding: 20px; text-align: center; font-size: 11px; color: #6c757d; max-width: 600px; margin: 0 auto;'>\n"
                "    Cet e-mail a été envoyé par l'Atelier Blanc.<br>\n"
                f"    Pour ne plus recevoir nos e-mails, <a href='{unsubscribe}' target='_blank' style='color: #007bff;'>cliquez ici pour vous désabonner</a>.\n"
                "  </div>\n"
                "</body>\n"
                "</html>"
            )
            send_mail_async(
                mail_id=task["notif_id"],
                to_emails=task["to_email"],
                subject=subject,
                text_content=text_content,
                html_content=html_content,
                callback=on_mail_sent,
            )

    dlg_confirm_notify = ft.AlertDialog(
        modal=True,
        title=ft.Row([
            ft.Icon(ft.Icons.FORWARD_TO_INBOX, color=ft.Colors.TEAL_700, size=28),
            ft.Text("Notifier les membres", weight=ft.FontWeight.BOLD),
        ], spacing=10),
        content=dlg_notify_content,
        actions=[
            ft.TextButton("Annuler", on_click=on_cancel_notify),
            ft.Button(
                "Envoyer les notifications",
                color=ft.Colors.WHITE,
                bgcolor=ft.Colors.TEAL_700,
                on_click=confirm_send_notifications,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    def admin_notify_click(e):
        db = SessionLocal()
        try:
            notifs = crud.get_pending_or_failed_notifications(db)
            count = len(notifs)
        finally:
            db.close()

        if count == 0:
            status_text.value = "Aucune notification en attente ou en échec à envoyer."
            status_text.color = ft.Colors.BLUE_700
            myupdate(page)
            return

        dlg_notify_content.value = (
            f"Il y a actuellement {count} notification(s) en attente à envoyer.\n\n"
            f"Confirmez-vous l'envoi des e-mails de notification à tous les membres utilisateurs concernés ?"
        )
        if dlg_confirm_notify in page._dialogs.controls:
            page._remove_dialog(dlg_confirm_notify)
        page.show_dialog(dlg_confirm_notify)

    btn_admin_notify = ft.Button(
        "Notifier",
        icon=ft.Icons.SEND,
        color=ft.Colors.WHITE,
        bgcolor=ft.Colors.TEAL_700,
        height=45,
        on_click=admin_notify_click,
    )

    btn_admin_delete = ft.IconButton(
        # "Supprimer",
        icon=ft.Icons.DELETE_FOREVER,
        style=ft.ButtonStyle(
            # Gère la couleur de l'icône selon l'état
            color={
                ft.ControlState.DEFAULT: ft.Colors.WHITE,
                ft.ControlState.DISABLED: ft.Colors.GREY_600,
            },
            # Gère la couleur de fond selon l'état
            bgcolor={
                ft.ControlState.DEFAULT: ft.Colors.RED_700,
                ft.ControlState.DISABLED: ft.Colors.GREY_300,
            },
        ),
        # icon_size=45,
        on_click=on_admin_delete_click,
        disabled=True,
    )
 
    admin_link_exit = ft.Text(
        "admin (actif)",
        size=12,
        color=ft.Colors.BLUE_900,
        weight=ft.FontWeight.BOLD,
        style=ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE),
    )

    async def on_toggle_admin(e):
        if not is_admin[0]:
            client_ip = page.client_ip or "127.0.0.1"
            now = time.time()
            ip_data = admin_login_attempts.get(client_ip, {"failed_attempts": 0, "locked_until": 0.0})
            entered_pwd = (txt_email.value or "").strip()
            display_pwd = entered_pwd if entered_pwd else "<vide>"

            # Vérifier si l'adresse IP est actuellement bloquée
            if ip_data.get("locked_until", 0.0) > now:
                remaining_sec = int(ip_data["locked_until"] - now) + 1
                security_logger.warning(
                    f"[ADMIN_AUTH] Tentative de connexion admin REJETÉE (IP {client_ip} bloquée, {remaining_sec}s restantes) - Valeur essayée: '{display_pwd}'"
                )
                status_text.value = (
                    f"Accès administrateur bloqué (IP {client_ip})."
                )
                status_text.color = ft.Colors.RED
                myupdate(page)
                return

            # Si la période de pénalité est terminée, réinitialiser le compteur
            if ip_data.get("locked_until", 0.0) > 0 and ip_data["locked_until"] <= now:
                ip_data = {"failed_attempts": 0, "locked_until": 0.0}
                admin_login_attempts[client_ip] = ip_data

            # Mot de passe lu depuis le champ Email (ADMIN_PASSWORD ou API_KEY)
            valid_passwords = {
                p for p in [
                    os.getenv("ADMIN_PASSWORD"),
                    os.getenv("API_KEY"),
                ] if p
            }
            if entered_pwd and entered_pwd in valid_passwords:
                # Connexion réussie : réinitialisation des échecs pour cette IP
                admin_login_attempts[client_ip] = {"failed_attempts": 0, "locked_until": 0.0}
                security_logger.info(
                    f"[ADMIN_AUTH] Connexion admin RÉUSSIE depuis l'IP {client_ip}."
                )
                is_admin[0] = True
                txt_email.value = "" # contain password
                autocompleted_email[0] = None
                status_text.value = "Mode administrateur activé."
                status_text.color = ft.Colors.BLUE_800

                registration_form.visible = False
                admin_form.visible = True

                dd_admin_sessions.value = NEW_SESSION_KEY
                txt_admin_atelier.value = ""
                txt_admin_date.value = ""
                txt_admin_capacity.value = "10"
                btn_admin_delete.disabled = True
                btn_admin_save.content = "Créer"

                # Forcer la reconstruction des colonnes et tables
                main_tables.clear()
                wait_tables.clear()
                tab_scroll_cols.clear()
                tab_bar.tabs.clear()
                tab_bar_view.controls.clear()
                await load_data()
                myupdate(page)
            else:
                current_fails = ip_data.get("failed_attempts", 0) + 1
                if current_fails >= MAX_FAILED_ATTEMPTS:
                    locked_until = now + LOCKOUT_DURATION
                    admin_login_attempts[client_ip] = {
                        "failed_attempts": current_fails,
                        "locked_until": locked_until
                    }
                    security_logger.error(
                        f"[ADMIN_AUTH] ÉCHEC connexion admin depuis l'IP {client_ip} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                        f"PÉNALITÉ ACTIVÉE : IP bloquée pendant {LOCKOUT_DURATION}s. "
                        f"Valeur erronée essayée: '{display_pwd}'"
                    )
                    status_text.value = (
                        f"Mot de passe incorrect. {MAX_FAILED_ATTEMPTS} tentatives échouées : "
                        f"accès administrateur bloqué (IP {client_ip})."
                    )
                    status_text.color = ft.Colors.RED
                else:
                    admin_login_attempts[client_ip] = {
                        "failed_attempts": current_fails,
                        "locked_until": 0.0
                    }
                    security_logger.warning(
                        f"[ADMIN_AUTH] ÉCHEC connexion admin depuis l'IP {client_ip} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                        f"Valeur erronée essayée: '{display_pwd}'"
                    )
                    status_text.value = (
                        f"Mot de passe administrateur incorrect (email). "
                        f"Tentative {current_fails}/{MAX_FAILED_ATTEMPTS} avant blocage."
                    )
                    status_text.color = ft.Colors.RED
                myupdate(page)
        else:
            client_ip = page.client_ip or "127.0.0.1"
            security_logger.info(f"[ADMIN_AUTH] Déconnexion du mode admin depuis l'IP {client_ip}.")
            is_admin[0] = False
            status_text.value = "Mode administrateur désactivé."
            status_text.color = ft.Colors.GREY_700

            registration_form.visible = True
            admin_form.visible = False

            # Forcer la reconstruction des colonnes et tables
            main_tables.clear()
            wait_tables.clear()
            tab_scroll_cols.clear()
            tab_bar.tabs.clear()
            tab_bar_view.controls.clear()
            await load_data()
            myupdate(page)

    btn_admin = ft.TextButton(
        content=admin_link,
        tooltip="Cliquer pour basculer en mode administrateur",
        on_click=on_toggle_admin,
    )

    btn_admin_exit = ft.TextButton(
        content=admin_link_exit,
        tooltip="Cliquer pour quitter le mode administrateur",
        on_click=on_toggle_admin,
    )

    actions_row = ft.Row(
        controls=[btn_submit, btn_admin],
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
    )

    admin_actions_row = ft.Row(
        controls=[btn_admin_save, btn_admin_notify, btn_admin_delete, btn_admin_exit],
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
        spacing=10,
    )

    # Formulaire d'inscription : Email -> Prénom -> Nom -> Téléphone -> Session (mode normal)
    registration_form = ft.Column([
        ft.Text("Formulaire d'inscription", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
        txt_email,
        txt_prenom,
        txt_nom,
        txt_tel,
        dd_session,
        actions_row,
    ], spacing=12, visible=True)

    # Formulaire de gestion des sessions (mode administrateur seulement)
    admin_form = ft.Column([
        ft.Text("Gestion des sessions", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
        dd_admin_sessions,
        txt_admin_atelier,
        txt_admin_date,
        txt_admin_capacity,
        admin_actions_row,
    ], spacing=12, visible=False)

    # Section formulaire contenant le formulaire actif et le texte de statut
    form_section = ft.Column([
        registration_form,
        admin_form,
        status_text,
    ], spacing=8)

    await load_data()

    # En-tête avec titre "Atelier Blanc" et sous-titre "Modèle vivant"
    header_section = ft.Column([
        ft.Row([
            ft.Icon(ft.Icons.PALETTE, size=38, color=ft.Colors.BLUE_900),
            ft.Text("Atelier Blanc", theme_style=ft.TextThemeStyle.HEADLINE_LARGE, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
        ], alignment=ft.MainAxisAlignment.START, spacing=12),
        ft.Text("Modèle vivant", theme_style=ft.TextThemeStyle.TITLE_LARGE, italic=True, color=ft.Colors.GREY_800),
    ], spacing=4)

    # Liste des inscrits par atelier
    tables_section = ft.Column([
        ft.Text("Inscrits par Atelier", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
        tabs_control
    ], spacing=12, key="tables_section")

    page.add(
        ft.Column([
            header_section,
            ft.Divider(color=ft.Colors.BLUE_200, thickness=2),
            form_section,
            ft.Divider(),
            tables_section,
        ], spacing=15)
    )

    # Synchronisation temps réel multi-clients
    async def on_broadcast(message):
        if message == "refresh":
            try:
                sess = getattr(page, "session", None)
                if sess is None or sess.connection is None:
                    return
            except Exception:
                return
            try:
                await load_data()
                myupdate(page)
            except Exception as ex:
                logger.error(f"Erreur lors de l'actualisation pubsub : {ex}")

    page.pubsub.subscribe(on_broadcast)

    # Gestion de la déconnexion et reconnexion éventuelle de la page
    def page_disconnect(e):
        # on_disconnect ne signifie pas nécessairement que la session est détruite.
        # Flet conserve la session pendant un délai configurable afin de permettre une reconnexion.
        # 'on_close' intervient lorsque cette session expire.
        try:
            page.pubsub.unsubscribe_all()
        except Exception:
            pass

        try:
            ip = page.client_ip or "127.0.0.1"
            security_logger.info(f"[DÉCONNEXION] Client déconnecté : (IP: {ip} - session {page.session.id})")
        except Exception:
            pass

        # Reset form inputs
        # TODO Prevents GUI blocking issue (unknown cause)
        # blocking appears when existing email is filled-in
        # or issue with txt_email.on_change ?
        # These lines don't work if placed in page_connect()
        txt_email.value = ""
        txt_prenom.value = ""
        txt_nom.value = ""
        txt_tel.value = ""
        dd_session.value = None
        real_telephone[0] = None
        status_text.value = ""
        autocompleted_email[0] = None

    page.on_disconnect = page_disconnect

    async def page_connect(e):
        # Reconnexion d'un client à une session existante
        # 'main(page)' est n'appelé que lors de la création initiale de la session
        try:
            ip = page.client_ip or "127.0.0.1"
            security_logger.info(f"[RECONNEXION] Client reconnecté : (IP: {ip} - session {page.session.id})")
            # page.overlay.clear() # Élimine les résidus de widgets masqués (popups, datepickers) qui bloquent souvent l'interface
            # page.clean()
            # page.add()
            await load_data()
            page.pubsub.subscribe(on_broadcast)
            myupdate(page)
        except Exception:
            pass

    page.on_connect = page_connect
