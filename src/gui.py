# Copyright 2026 Stéphane Peillon
# SPDX-License-Identifier: Apache-2.0

import os
import time
import asyncio
import logging
import weakref
from pathlib import Path
from datetime import datetime, date, timezone
from zoneinfo import ZoneInfo
import flet as ft
from .database import SessionLocal
from . import crud
from . import schemas
from . import models
from .constants import (
    MAX_STRING_LENGTH,
    BAD_PASSWD_PENALTY,
    MAX_FAILED_ATTEMPTS,
    LOCKOUT_DURATION,
    NEW_SESSION_KEY,
    DEFAULT_SESSION_CAPACITY,
    DEFAULT_WIDGET_HEIGHT,
    SUBSCRIPTION_START_DATE,
    MAX_REGISTRATIONS,
)
from .crud import get_current_subscription_year
from typing import Optional
from string import Template
import html
from .mail_notification import send_mail_async
from .security import (
    security_logger,
    admin_login_attempts,
    admin_auth_cache,
    constant_time_compare,
)

logger = logging.getLogger(__name__)
# ft.context.disable_auto_update()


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

def format_phone_number(tel:str) -> str:
    # group phone number by digit pairs
    tel = tel.replace(" ", "")
    single = len(tel) % 2

    groups = []
    if single:
        groups.append(tel[0])

    groups.extend(
        tel[i:i+2]
        for i in range(single, len(tel), 2)
    )

    return " ".join(groups)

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
    except Exception:
        today = datetime.now().date()

    if isinstance(s.date, datetime):
        sess_date = s.date.astimezone(tz).date() if s.date.tzinfo is not None else s.date.date()
    elif isinstance(s.date, date):
        sess_date = s.date
    else:
        return True
    return sess_date >= today

def session_recency_key(s):
    """
    Clé de tri des sessions.
    Priorité à la date de la session, puis à la date de création, puis à l'id.
    """
    if s.date:
        d = s.date if isinstance(s.date, date) and not isinstance(s.date, datetime) else s.date.date()
    elif s.created_at:
        d = s.created_at.date()
    else:
        d = date.min
    return (d, s.id)

def load_templates(path):
    # Load mail templates
    content = Path(path).read_text(encoding="utf-8")

    _, content = content.split("---SUBJECT---", 1)
    subject, content = content.split("---TEXT---", 1)
    text, html_content = content.split("---HTML---", 1)

    return (
        Template(subject.strip()),
        Template(text.strip()),
        Template(html_content.strip())
    )
    
def myupdate(page: ft.Page):
    try:
        page.update() 
    except Exception as e:
        print(f"page.update() : {e}")

async def flet_main(page: ft.Page):
    ip = page.client_ip or "127.0.0.1"
    security_logger.info(f"[CONNECTION] Client connecté : (IP: {ip} - session {page.session.id})")
    security_logger.info(page.client_user_agent)
    security_logger.info(page.platform)

    ####################
    # Page configuration
    ####################
    loop = asyncio.get_running_loop()
    page._dialogs._parent = weakref.ref(page)
    page._overlay._parent = weakref.ref(page)
    page.title = "Atelier Blanc - Modèle vivant"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 12
    page.scroll = ft.ScrollMode.AUTO

    # Définir la langue principale de la page en français
    page.locale_string = "fr_FR"
    
    # Paramétrage de la langue
    page.locale_configuration = ft.LocaleConfiguration(
        supported_locales=[
            ft.Locale("fr", "FR"),  # Ajoute le français à la liste des langues supportées
        ],
        current_locale=ft.Locale("fr", "FR")  # Force l'affichage immédiat en français
    )
    

    ##########################
    # reference state of forms
    ##########################

    # Ideally dictionary page.session.store is reserved for that usage
    state = {
        "is_connected": True,
        "prenom": "",
        "nom": "",
        "tel": "",
    }
    context_pool = {
        # État booléen du mode administrateur
        "is_admin": False,
        # Suivi de l'email auto-complété
        "autocompleted_email": None,
        # Variable pour mémoriser le vrai numéro de téléphone lors de l'auto-complétion
        "real_telephone": None,
    }


    #######################
    # Widget reference pool
    #######################

    widget_pool = {
        # Isolated widgets
        "dd_session": None,
        "txt_email": None,
        "txt_prenom": None,
        "txt_nom": None,
        "txt_tel": None,

        "tab_bar": None,
        "tab_bar_view": None,
        "tabs_control": None,
        # Dictionnaires pour stocker les tables principales et d'attente par session_id
        "main_tables": {},
        "wait_tables": {},
        "wait_containers": {},
        "tab_scroll_cols": {},

        "dd_admin_sessions": None,
        "txt_admin_atelier": None,
        "txt_admin_date": None,
        "txt_admin_start_time": None,
        "txt_admin_end_time": None,
        "date_picker": None,
        "start_time_picker": None,
        "end_time_picker": None,
        "txt_admin_capacity": None,
        "dlg_confirm_content": None,
        "dlg_confirm_delete": None,
        "btn_admin_save": None,
        "dlg_notify_content": None,
        "dlg_confirm_notify": None,
        "btn_admin_notify": None,
        "btn_admin_delete": None,
        "admin_link_exit": None,

        # Compound widgets
        "registration_form": None,
        "admin_form": None,
        "status_text": None, # Feedback message
        "main_column": None,
    }


    # Si l'utilisateur modifie manuellement le téléphone dans le formulaire
    def on_tel_changed(e):
        if "*" not in (widget_pool["txt_tel"].value or ""):
            context_pool["real_telephone"] = format_phone_number(widget_pool["txt_tel"].value.strip()) if widget_pool["txt_tel"].value else None


    # Auto-complétion dès que l'adresse email est saisie ou modifiée
    def on_email_changed(e):
        # print("on_email_changed()", widget_pool["txt_email"].value)
        email_val = (widget_pool["txt_email"].value or "").strip().lower()
        if "@" in email_val and "." in email_val[email_val.index("@"):]:
            db = SessionLocal()
            try:
                user = crud.get_user_by_email(db, email_val)
                # print("after crud.get_user_by_email)", user)
                if user:
                    widget_pool["txt_prenom"].value = user.prenom or ""
                    widget_pool["txt_nom"].value = user.nom or ""
                    # Mémoriser le vrai numéro et n'afficher que le numéro masqué dans le formulaire
                    context_pool["real_telephone"] = user.telephone
                    widget_pool["txt_tel"].value = mask_telephone(user.telephone)
                    widget_pool["status_text"].value = f"Utilisateur reconnu : {user.prenom} {user.nom}"
                    widget_pool["status_text"].color = ft.Colors.BLUE_700
                    context_pool["autocompleted_email"] = email_val
                    myupdate(page)
                    return
                else:
                    # L'email est valide mais n'existe pas en base
                    if context_pool["autocompleted_email"] is not None:
                        widget_pool["txt_prenom"].value = ""
                        widget_pool["txt_nom"].value = ""
                        widget_pool["txt_tel"].value = ""
                        context_pool["real_telephone"] = None
                        widget_pool["status_text"].value = ""
                        context_pool["autocompleted_email"] = None
                        myupdate(page)
                        return
            finally:
                db.close()
        else:
            # L'email a été effacé ou n'est plus une adresse valide
            if context_pool["autocompleted_email"] is not None:
                widget_pool["txt_prenom"].value = ""
                widget_pool["txt_nom"].value = ""
                widget_pool["txt_tel"].value = ""
                context_pool["real_telephone"] = None
                widget_pool["status_text"].value = ""
                context_pool["autocompleted_email"] = None
                myupdate(page)


    def on_tabs_changed(e):
        try:
            # for the python server to know the current tab
            # and thus to not change the current tab when a load_data() refreshes the display
            widget_pool["tabs_control"].selected_index = int(e.data)
            # Recalculer la hauteur du TabBarView pour l'onglet nouvellement sélectionné
            update_tabbarview_height()
        except (ValueError, TypeError):
            pass

    def update_tabbarview_height():
        """Calcule et applique la hauteur du TabBarView en fonction du contenu
        de l'onglet actuellement sélectionné, pour éviter la scrollbar interne."""
        try:
            selected_idx = widget_pool["tabs_control"].selected_index
            if selected_idx is None:
                return
            # Récupérer les IDs de session dans l'ordre des onglets
            # Ils correspondent aux clés de widget_pool["main_tables"] / wait_tables
            session_ids = list(widget_pool["main_tables"].keys())
            if not session_ids or selected_idx >= len(session_ids):
                return
            sess_id = session_ids[selected_idx]

            tbl_main = widget_pool["main_tables"].get(sess_id)
            tbl_wait = widget_pool["wait_tables"].get(sess_id)
            wait_container = widget_pool["wait_containers"].get(sess_id)

            if not tbl_main:
                return

            # Estimation des hauteurs (en pixels)
            # Basé sur les dimensions Material Design par défaut
            ROW_HEIGHT = 48      # hauteur approximative d'une ligne DataTable
            HEADER_ROW_HEIGHT = 48  # ligne d'en-tête du tableau
            SECTION_HEADER_HEIGHT = 55  # Row avec Icon + Text ("Inscrits confirmés", "Liste d'attente")
            DIVIDER_HEIGHT = 20
            CONTAINER_PADDING_V = 10  # padding vertical du Container (haut et bas)

            main_rows = len(tbl_main.rows)
            main_height = (
                SECTION_HEADER_HEIGHT
                + HEADER_ROW_HEIGHT
                + main_rows * ROW_HEIGHT
            )

            wait_height = 0
            if wait_container and wait_container.visible and tbl_wait:
                wait_rows = len(tbl_wait.rows)
                wait_height = (
                    DIVIDER_HEIGHT
                    + SECTION_HEADER_HEIGHT
                    + HEADER_ROW_HEIGHT
                    + wait_rows * ROW_HEIGHT
                )

            total_height = CONTAINER_PADDING_V + main_height + wait_height + CONTAINER_PADDING_V

            # Hauteur minimale pour éviter un TabBarView trop petit
            min_height = 570  # 420
            # Hauteur maximale pour ne pas dépasser l'écran (laisser place au formulaire)
            max_height = 600

            # widget_pool["tab_bar_view"].height = max(min_height, min(total_height, max_height))
            widget_pool["tab_bar_view"].height = max(min_height, total_height)
        except Exception:
            # En cas d'erreur, ne pas bloquer l'affichage
            pass


    def create_table(is_waitlist=False):
        cols = [
            ft.DataColumn(ft.Text("Rang" if is_waitlist else "N°", weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("Prénom", weight=ft.FontWeight.BOLD)),
            ft.DataColumn(ft.Text("Nom", weight=ft.FontWeight.BOLD)),
        ]
        if context_pool["is_admin"]:
            cols.append(ft.DataColumn(ft.Text("Email", weight=ft.FontWeight.BOLD)))
            cols.append(ft.DataColumn(ft.Text("Téléphone", weight=ft.FontWeight.BOLD)))
        cols.append(ft.DataColumn(ft.Text("Date", weight=ft.FontWeight.BOLD)))
        if context_pool["is_admin"]:
            cols.append(ft.DataColumn(ft.Text("Cotisation\nannuelle", weight=ft.FontWeight.BOLD)))
            cols.append(ft.DataColumn(ft.Text("Action", weight=ft.FontWeight.BOLD)))
        return ft.DataTable(
            column_spacing=18,
            columns=cols,
            rows=[]
        )

    def define_subscription_button_state(cur_state, increment: bool=False):
        new_state = cur_state
        if increment:
            if cur_state is True:
                new_state = False
            elif cur_state is False:
                new_state = None
            else:
                new_state = True

        if new_state is True:
            icon = ft.Icons.CHECK_BOX
            color = ft.Colors.BLUE_800
        elif new_state is False:
            icon = ft.Icons.CHECK_BOX_OUTLINE_BLANK
            color = ft.Colors.GREY_700
        else:
            icon = ft.Icons.INDETERMINATE_CHECK_BOX
            color = ft.Colors.ORANGE_600
        return icon, color, new_state
                            
    async def load_data(selected_session_id: Optional[int] = None, highlight_reg_id: Optional[int] = None):
        """
        Load data from database
        Update content of Flet widgets from database (also reallocate for table contents)
        """
        save_txt_email_on_change = widget_pool["txt_email"].on_change
        widget_pool["txt_email"].on_change = None # to prevent a deadlock
        db = SessionLocal()
        try:
            # Read all atelier sessions and keep only non-past and non-cancelled ones
            all_sessions = crud.get_sessions(db)
            sessions = [s for s in all_sessions if is_session_not_past(s) and not s.cancelled]
            
            # Update user dropdown menu content
            sorted_sessions = sorted(sessions, key=session_recency_key, reverse=False)
            dd_options = []
            for s in sorted_sessions:
                date_lbl = f" - {s.date.strftime('%d/%m/%Y')}" if s.date else ""
                time_lbl = ""
                if s.start_time:
                    # time_lbl = f" ({s.start_time.strftime('%H:%M')}" + (f"-{s.end_time.strftime('%H:%M')}" if s.end_time else "") + ")"
                    time_lbl = f" - {s.start_time.strftime('%H:%M')}"
                dd_options.append(
                    ft.dropdown.Option(
                        key=str(s.id),
                        text=f"{s.atelier}{date_lbl}{time_lbl}  ({s.capacity} places)"
                    )
                )
            widget_pool["dd_session"].options = dd_options
            if widget_pool["dd_session"].value and not any(opt.key == widget_pool["dd_session"].value for opt in dd_options):
                widget_pool["dd_session"].value = None
                widget_pool["dd_session"].text = ""
            # If there is only one session, select it by default
            if len(dd_options) == 1:
                widget_pool["dd_session"].value = dd_options[0].key

            # Update admin sessions dropdown (with '<Nouvelle>' in first position)
            admin_opts = [ft.dropdown.Option(key=NEW_SESSION_KEY, text=NEW_SESSION_KEY)]
            for s in sorted_sessions:
                date_lbl = f" - {s.date.strftime('%d/%m/%Y')}" if s.date else ""
                time_lbl = ""
                if s.start_time:
                    #time_lbl = f" ({s.start_time.strftime('%H:%M')}" + (f"-{s.end_time.strftime('%H:%M')}" if s.end_time else "") + ")"
                    time_lbl = f" - {s.start_time.strftime('%H:%M')}"
                admin_opts.append(ft.dropdown.Option(key=str(s.id), text=f"{s.atelier}{date_lbl}{time_lbl}"))
            widget_pool["dd_admin_sessions"].options = admin_opts

            # Fill in other widgets according to session content
            if widget_pool["dd_admin_sessions"].value and not any(opt.key == widget_pool["dd_admin_sessions"].value for opt in admin_opts):
                widget_pool["dd_admin_sessions"].value = NEW_SESSION_KEY
                widget_pool["txt_admin_atelier"].value = ""
                widget_pool["txt_admin_date"].value = ""
                widget_pool["txt_admin_start_time"].value = ""
                widget_pool["txt_admin_end_time"].value = ""
                widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
                widget_pool["btn_admin_delete"].disabled = True
                widget_pool["btn_admin_save"].content = "Créer"
                widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"
            elif widget_pool["dd_admin_sessions"].value and widget_pool["dd_admin_sessions"].value != NEW_SESSION_KEY:
                curr_sess = next((s for s in sessions if str(s.id) == widget_pool["dd_admin_sessions"].value), None)
                if curr_sess:
                    widget_pool["txt_admin_atelier"].value = curr_sess.atelier or ""
                    widget_pool["txt_admin_date"].value = curr_sess.date.strftime("%d/%m/%Y") if curr_sess.date else ""
                    widget_pool["txt_admin_start_time"].value = curr_sess.start_time.strftime("%H:%M") if curr_sess.start_time else ""
                    widget_pool["txt_admin_end_time"].value = curr_sess.end_time.strftime("%H:%M") if curr_sess.end_time else ""
                    widget_pool["txt_admin_capacity"].value = str(curr_sess.capacity) if curr_sess.capacity is not None else DEFAULT_SESSION_CAPACITY
                    widget_pool["btn_admin_delete"].disabled = False
                    widget_pool["btn_admin_save"].content = "Sauver"
                    widget_pool["btn_admin_save"].tooltip="Cliquer pour mettre à jour la session"

            # Rebuild tabs with user registrations if session list changed
            existing_tabs_keys = list(widget_pool["main_tables"].keys())
            current_session_ids = [s.id for s in sorted_sessions]

            if set(existing_tabs_keys) != set(current_session_ids) or len(widget_pool["tab_bar"].tabs) == 0:
                widget_pool["main_tables"].clear()
                widget_pool["wait_tables"].clear()
                widget_pool["wait_containers"].clear()
                widget_pool["tab_scroll_cols"].clear()
                widget_pool["tab_bar"].tabs.clear()
                widget_pool["tab_bar_view"].controls.clear()

                if sessions:
                    for sess in sorted_sessions:
                        tbl_main = create_table(is_waitlist=False)
                        tbl_wait = create_table(is_waitlist=True)
                        widget_pool["main_tables"][sess.id] = tbl_main
                        widget_pool["wait_tables"][sess.id] = tbl_wait

                        wait_box = ft.Column([
                            ft.Row([
                                ft.Icon(ft.Icons.HOURGLASS_TOP, color=ft.Colors.ORANGE_800, size=20),
                                ft.Text("Liste d'attente", weight=ft.FontWeight.BOLD, size=16, color=ft.Colors.ORANGE_900),
                            ], spacing=8),
                            ft.Row([tbl_wait], scroll=ft.ScrollMode.AUTO)
                        ], visible=False, spacing=10, expand=True)
                        widget_pool["wait_containers"][sess.id] = wait_box

                        tab_scroll_col = ft.Column([
                            ft.Row([
                                ft.Icon(ft.Icons.CHECK_CIRCLE, color=ft.Colors.GREEN_700, size=20),
                                ft.Text("Inscrits confirmés (Places principales)", weight=ft.FontWeight.BOLD, size=16, color=ft.Colors.GREEN_900),
                            ], spacing=8),
                            ft.Row([tbl_main], scroll=ft.ScrollMode.AUTO),
                            ft.Divider(height=20),
                            wait_box
                        ], scroll=ft.ScrollMode.AUTO, expand=True)
                        widget_pool["tab_scroll_cols"][sess.id] = tab_scroll_col

                        tab_content = ft.Container(
                            content=tab_scroll_col,
                            padding=10,
                            expand=True
                        )

                        tab_text = f"{sess.atelier}"
                        if sess.date:
                            tab_text += f"\n{sess.date.strftime('%d/%m/%Y')}"
                        if sess.start_time:
                            time_str = f" {sess.start_time.strftime('%H:%M')}"
                            if sess.end_time:
                                time_str += f"-{sess.end_time.strftime('%H:%M')}"
                            tab_text += time_str
                        widget_pool["tab_bar"].tabs.append(
                            ft.Tab(
                                label=tab_text,
                            )
                        )
                        widget_pool["tab_bar_view"].controls.append(tab_content)

                    widget_pool["tabs_control"].length = len(sessions)
                    if widget_pool["tabs_control"].selected_index is None or widget_pool["tabs_control"].selected_index >= len(sessions):
                        widget_pool["tabs_control"].selected_index = 0
                else:
                    widget_pool["tab_bar"].tabs.append(
                        ft.Tab(label="Aucune session")
                    )
                    widget_pool["tab_bar_view"].controls.append(
                        ft.Container(
                            content=ft.Text("Aucun atelier programmé pour le moment.", italic=True, size=14, color=ft.Colors.GREY_600),
                            padding=20,
                            expand=True
                        )
                    )
                    widget_pool["tabs_control"].length = 1
                    widget_pool["tabs_control"].selected_index = 0

            # Reset table rows
            for tbl in widget_pool["main_tables"].values():
                tbl.rows.clear()
            for tbl in widget_pool["wait_tables"].values():
                tbl.rows.clear()

            current_sub_year = get_current_subscription_year(start_date=SUBSCRIPTION_START_DATE)
            year_subs = crud.get_subscriptions_by_year(db, current_sub_year)
            user_sub_map = {s.user_id: s.paid for s in year_subs}

            # Remplir les tables par session selon l'ordre d'inscription (id croissant)
            for i, sess in enumerate(sorted_sessions):
                regs = crud.get_registrations_by_session(db, sess.id)
                capacity = sess.capacity

                main_regs = regs[:capacity]
                wait_regs = regs[capacity:]

                def on_check_subscription_handler(r_id):
                    def update_icon(btn):
                        btn.icon, btn.icon_color, btn.data = define_subscription_button_state(btn.data, increment=True)

                    async def check_click(e):
                        # Cotisation annuelle
                        # e.control.selected = not e.control.selected  # we use .data instead
                        widget_pool["status_text"].value = ""
                        widget_pool["status_text"].color = ft.Colors.GREEN_700
                        update_icon(e.control)

                        # Enregistrement du contenu de btn.data dans la table SQL subscriptions
                        db_sub = SessionLocal()
                        try:
                            reg = crud.get_registration_by_id(db_sub, r_id)
                            if reg:
                                cur_year = get_current_subscription_year(start_date=SUBSCRIPTION_START_DATE)
                                crud.set_subscription(db_sub, user_id=reg.user_id, year=cur_year, paid=e.control.data)
                        finally:
                            db_sub.close()
                        await load_data()
                        myupdate(page)
                        page.pubsub.send_others("refresh")
                    return check_click

                def on_make_delete_handler(r_id, order_display=None):
                    async def delete_click(e):
                        db_del = SessionLocal()
                        try:
                            crud.delete_registration(db_del, r_id)
                            disp = order_display if order_display else f"#{r_id}"
                            widget_pool["status_text"].value = f"Inscription {disp} supprimée avec succès."
                            widget_pool["status_text"].color = ft.Colors.ORANGE_700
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
                    if context_pool["is_admin"]:
                        cells.append(ft.DataCell(ft.Text(user.email if user else "-")))
                        cells.append(ft.DataCell(ft.Text(user.telephone or "-")))
                    cells.append(ft.DataCell(ft.Text(date_str, weight=hl_weight, color=hl_text_color)))
                    if context_pool["is_admin"]:
                        sub_paid = user_sub_map.get(user.id, False) if user else False
                        btn_icon, btn_color, _ = define_subscription_button_state(sub_paid)
                        cells.append(ft.DataCell(ft.IconButton(
                            icon=btn_icon,  # Icône selon l'état actuel
                            # selected_icon=ft.Icons.CHECK_BOX,       # Icône quand coché
                            icon_color=btn_color,
                            # selected_icon_color=ft.Colors.BLUE_800,
                            # selected=sub_paid is True,              # État initial
                            data=sub_paid,  # False, True or None to emulate 3 states
                            tooltip="Cocher 2 fois si payée,\n1 fois si séance d'essai",
                            on_long_press=on_check_subscription_handler(reg.id)
                        )))
                        cells.append(
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.Icons.DELETE,
                                    icon_color=ft.Colors.RED_400,
                                    tooltip="Supprimer l'inscription",
                                    on_long_press=on_make_delete_handler(reg.id, f"#{idx}")
                                )
                            )
                        )
                    row = ft.DataRow(cells=cells, color=hl_color)
                    widget_pool["main_tables"][sess.id].rows.append(row)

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
                    if context_pool["is_admin"]:
                        cells.append(ft.DataCell(ft.Text(user.email if user else "-")))
                        cells.append(ft.DataCell(ft.Text(user.telephone or "-")))
                    cells.append(ft.DataCell(ft.Text(date_str, weight=hl_weight, color=hl_text_color)))
                    if context_pool["is_admin"]:
                        sub_paid = user_sub_map.get(user.id, False) if user else False
                        btn_icon, btn_color, _ = define_subscription_button_state(sub_paid)
                        cells.append(ft.DataCell(ft.IconButton(
                            icon=btn_icon,  # Icône selon l'état actuel
                            # selected_icon=ft.Icons.CHECK_BOX,       # Icône quand coché
                            icon_color=btn_color,
                            # selected_icon_color=ft.Colors.BLUE_800,
                            # selected=sub_paid is True,              # État initial
                            data=sub_paid,  # False, True or None to emulate 3 states
                            tooltip="Cocher 2 fois si payée,\n1 fois si séance d'essai",
                            on_long_press=on_check_subscription_handler(reg.id)
                        )))
                        cells.append(
                            ft.DataCell(
                                ft.IconButton(
                                    icon=ft.Icons.DELETE,
                                    icon_color=ft.Colors.RED_400,
                                    tooltip="Supprimer de la liste d'attente",
                                    on_long_press=on_make_delete_handler(reg.id, f"(Attente #{idx})")
                                )
                            )
                        )
                    row = ft.DataRow(cells=cells, color=hl_color)
                    widget_pool["wait_tables"][sess.id].rows.append(row)

                # Rendre visible ou cacher la section liste d'attente
                widget_pool["wait_containers"][sess.id].visible = len(wait_regs) > 0

                # Titre de l'onglet avec résumé et date sous le nom
                date_line = f"\n{sess.date.strftime('%d/%m/%Y')}" if sess.date else ""
                if sess.start_time:
                    # time_str = f" {sess.start_time.strftime('%H:%M')}"
                    # if sess.end_time:
                    #     time_str += f"-{sess.end_time.strftime('%H:%M')}"
                    time_str = f" - {sess.start_time.strftime('%H:%M')}"
                    date_line += time_str
                tab_label = f"{sess.atelier} ({len(main_regs)}/{capacity})"
                if wait_regs:
                    tab_label += f" [+ {len(wait_regs)} en attente]"
                tab_label += date_line
                if i < len(widget_pool["tab_bar"].tabs):
                    widget_pool["tab_bar"].tabs[i].label = tab_label

            # Sélection automatique de l'onglet si une session spécifique est demandée
            if selected_session_id is not None:
                idx = next((i for i, s in enumerate(sorted_sessions) if s.id == selected_session_id), None)
                if idx is not None and 0 <= idx < len(sessions):
                    widget_pool["tabs_control"].selected_index = idx

            # Calculer et appliquer la hauteur du TabBarView selon l'onglet sélectionné
            update_tabbarview_height()

        finally:
            db.close()
            widget_pool["txt_email"].on_change = save_txt_email_on_change


    async def on_submit_click(e): # bouton S'inscrire
        if not widget_pool["txt_email"].value or not widget_pool["txt_prenom"].value or not widget_pool["txt_nom"].value:
            widget_pool["status_text"].value = "Veuillez remplir tous les champs obligatoires (*)."
            widget_pool["status_text"].color = ft.Colors.RED
            myupdate(page)
            return

        if not widget_pool["dd_session"].value:
            widget_pool["status_text"].value = "Veuillez sélectionner une session d'atelier (*)."
            widget_pool["status_text"].color = ft.Colors.RED
            myupdate(page)
            return

        target_session_id = None
        target_reg_id = None
        target_is_waitlist = False
        is_existing = False
        db = SessionLocal()
        try:
            session_id = int(widget_pool["dd_session"].value)
            email_clean = widget_pool["txt_email"].value.strip().lower()
            prenom_clean = widget_pool["txt_prenom"].value.strip()
            nom_clean = widget_pool["txt_nom"].value.strip()

            sess = crud.get_session_by_id(db, session_id)
            sess_name = sess.atelier if sess else "cette session"

            # Vérifier si l'utilisateur est déjà inscrit à cette même session
            existing_reg = crud.is_user_registered_to_session(db, email_clean, session_id)
            if existing_reg:
                regs = crud.get_registrations_by_session(db, session_id)
                pos = next((i for i, r in enumerate(regs, 1) if r.id == existing_reg.id), None)
                if sess and pos and pos > sess.capacity:
                    rang_attente = pos - sess.capacity
                    widget_pool["status_text"].value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}' (Liste d'attente #{rang_attente})."
                    target_is_waitlist = True
                elif pos:
                    widget_pool["status_text"].value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}' (Place confirmée #{pos})."
                    target_is_waitlist = False
                else:
                    widget_pool["status_text"].value = f"{prenom_clean} {nom_clean} est déjà inscrit(e) à '{sess_name}'."
                    target_is_waitlist = False
                widget_pool["status_text"].color = ft.Colors.ORANGE_800
                target_session_id = session_id
                target_reg_id = existing_reg.id
                is_existing = True
            else:
                # Vérifier le nombre total d'inscriptions pour cette session (inscrits + file d'attente)
                regs = crud.get_registrations_by_session(db, session_id)
                if len(regs) >= MAX_REGISTRATIONS:
                    widget_pool["status_text"].value = (
                        f"Nombre maximum d'inscriptions atteint pour cette session\n"
                        f"Impossible de s'inscrire"
                    )
                    widget_pool["status_text"].color = ft.Colors.RED
                    myupdate(page)
                    return

                # Déterminer la valeur réelle du téléphone à enregistrer
                tel_to_save = None
                if widget_pool["txt_tel"].value:
                    # Si le champ affiché contient des étoiles, on réutilise le vrai numéro mémorisé
                    if "*" in widget_pool["txt_tel"].value and context_pool["real_telephone"]:
                        tel_to_save = context_pool["real_telephone"]
                    else:
                        tel_to_save = format_phone_number(widget_pool["txt_tel"].value.strip())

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
                    widget_pool["status_text"].value = f"Atelier complet ({sess.capacity} places). {prenom_clean} est placé(e) en LISTE D'ATTENTE au rang #{attente_pos}."
                    widget_pool["status_text"].color = ft.Colors.ORANGE_800
                else:
                    target_is_waitlist = False
                    widget_pool["status_text"].value = f"Inscription de {prenom_clean} confirmée avec succès !"
                    widget_pool["status_text"].color = ft.Colors.GREEN_600

                target_session_id = session_id
                target_reg_id = new_reg.id if new_reg else None
                is_existing = False

                # Reset form inputs
                widget_pool["dd_session"].value = None
                widget_pool["dd_session"].text = ""
                widget_pool["txt_email"].value = ""
                widget_pool["txt_prenom"].value = ""
                widget_pool["txt_nom"].value = ""
                widget_pool["txt_tel"].value = ""
                context_pool["real_telephone"] = None
                context_pool["autocompleted_email"] = None

        except Exception as ex:
            widget_pool["status_text"].value = f"Erreur lors de l'inscription : {ex}"
            widget_pool["status_text"].color = ft.Colors.RED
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
            if target_is_waitlist and target_session_id in widget_pool["tab_scroll_cols"]:
                try:
                    await widget_pool["tab_scroll_cols"][target_session_id].scroll_to(offset=-1, duration=300)
                except Exception:
                    pass


    # DatePicker pour la saisie de date dans le formulaire admin
    def on_date_picked(e):
        dt_utc = e.control.value  # Reçoit la date UTC
        if dt_utc is not None:
            # Convertit vers le fuseau horaire local de l'utilisateur
            local_date = dt_utc.astimezone().date()
            widget_pool["txt_admin_date"].value = local_date.strftime("%d/%m/%Y")
            myupdate(page)


    def on_open_calendar(e):
        if widget_pool["txt_admin_date"].value:
            try:
                dt = datetime.strptime(widget_pool["txt_admin_date"].value.strip(), "%d/%m/%Y")
                widget_pool["date_picker"].value = dt
            except ValueError:
                pass
        if widget_pool["date_picker"] in page._dialogs.controls:
            page._remove_dialog(widget_pool["date_picker"])
        page.show_dialog(widget_pool["date_picker"])


    def on_start_time_picked(e):
        t = e.control.value
        if t is not None:
            widget_pool["txt_admin_start_time"].value = t.strftime("%H:%M")
            myupdate(page)


    def on_open_start_time(e):
        if widget_pool["txt_admin_start_time"].value:
            try:
                t = datetime.strptime(widget_pool["txt_admin_start_time"].value.strip(), "%H:%M").time()
                widget_pool["start_time_picker"].value = t
            except ValueError:
                pass
        if widget_pool["start_time_picker"] in page._dialogs.controls:
            page._remove_dialog(widget_pool["start_time_picker"])
        page.show_dialog(widget_pool["start_time_picker"])


    def on_end_time_picked(e):
        t = e.control.value
        if t is not None:
            widget_pool["txt_admin_end_time"].value = t.strftime("%H:%M")
            myupdate(page)


    def on_open_end_time(e):
        if widget_pool["txt_admin_end_time"].value:
            try:
                t = datetime.strptime(widget_pool["txt_admin_end_time"].value.strip(), "%H:%M").time()
                widget_pool["end_time_picker"].value = t
            except ValueError:
                pass
        if widget_pool["end_time_picker"] in page._dialogs.controls:
            page._remove_dialog(widget_pool["end_time_picker"])
        page.show_dialog(widget_pool["end_time_picker"])


    async def on_session_changed(e):
        # to select tab
        val = widget_pool["dd_session"].value
        db = SessionLocal()
        try:
            sess = crud.get_session_by_id(db, int(val))
            if sess:
               await load_data(selected_session_id=sess.id)
        finally:
            db.close()
        myupdate(page)


    async def on_admin_session_changed(e):
        val = widget_pool["dd_admin_sessions"].value
        if not val or val == NEW_SESSION_KEY:
            widget_pool["txt_admin_atelier"].value = ""
            widget_pool["txt_admin_date"].value = ""
            widget_pool["txt_admin_start_time"].value = ""
            widget_pool["txt_admin_end_time"].value = ""
            widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
            widget_pool["date_picker"].value = None
            widget_pool["start_time_picker"].value = None
            widget_pool["end_time_picker"].value = None
            widget_pool["btn_admin_delete"].disabled = True
            widget_pool["btn_admin_save"].content = "Créer"
            widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"
        else:
            db = SessionLocal()
            try:
                sess = crud.get_session_by_id(db, int(val))
                if sess:
                    widget_pool["txt_admin_atelier"].value = sess.atelier or ""
                    widget_pool["txt_admin_date"].value = sess.date.strftime("%d/%m/%Y") if sess.date else ""
                    widget_pool["txt_admin_start_time"].value = sess.start_time.strftime("%H:%M") if sess.start_time else ""
                    widget_pool["txt_admin_end_time"].value = sess.end_time.strftime("%H:%M") if sess.end_time else ""
                    widget_pool["txt_admin_capacity"].value = str(sess.capacity) if sess.capacity is not None else DEFAULT_SESSION_CAPACITY
                    widget_pool["date_picker"].value = sess.date if sess.date else None
                    widget_pool["start_time_picker"].value = sess.start_time if sess.start_time else None
                    widget_pool["end_time_picker"].value = sess.end_time if sess.end_time else None
                    widget_pool["btn_admin_delete"].disabled = False
                    widget_pool["btn_admin_save"].content = "Sauver"
                    widget_pool["btn_admin_save"].tooltip="Cliquer pour mettre à jour la session"

                    # to select tab
                    await load_data(selected_session_id=sess.id)
                else:
                    widget_pool["txt_admin_atelier"].value = ""
                    widget_pool["txt_admin_date"].value = ""
                    widget_pool["txt_admin_start_time"].value = ""
                    widget_pool["txt_admin_end_time"].value = ""
                    widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
                    widget_pool["date_picker"].value = None
                    widget_pool["start_time_picker"].value = None
                    widget_pool["end_time_picker"].value = None
                    widget_pool["btn_admin_delete"].disabled = True
                    widget_pool["btn_admin_save"].content = "Créer"
                    widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"
            except (ValueError, Exception) as err:
                logger.error(f"Erreur lors de la récupération de la session #{val}: {err}")
                widget_pool["txt_admin_atelier"].value = ""
                widget_pool["txt_admin_date"].value = ""
                widget_pool["txt_admin_start_time"].value = ""
                widget_pool["txt_admin_end_time"].value = ""
                widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
                widget_pool["date_picker"].value = None
                widget_pool["start_time_picker"].value = None
                widget_pool["end_time_picker"].value = None
                widget_pool["btn_admin_delete"].disabled = True
                widget_pool["btn_admin_save"].content = "Créer"
                widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"
            finally:
                db.close()
        myupdate(page)


    def on_cancel_delete(e):
        page.pop_dialog()

    async def on_confirm_delete_session(e):
        page.pop_dialog()
        if not widget_pool["dd_admin_sessions"].value or widget_pool["dd_admin_sessions"].value == NEW_SESSION_KEY:
            myupdate(page)
            return
        session_id = int(widget_pool["dd_admin_sessions"].value)
        db = SessionLocal()
        try:
            sess = crud.get_session_by_id(db, session_id)
            sess_name = sess.atelier if sess else f"#{session_id}"
            crud.delete_notifications_by_session(db, session_id)
            crud.delete_session(db, session_id)
            crud.create_notifications_for_session(db, session_id, action="delete")
            widget_pool["status_text"].value = f"Session '{sess_name}' et toutes ses inscriptions sont supprimées."
            widget_pool["status_text"].color = ft.Colors.ORANGE_800

            widget_pool["dd_session"].value = None
            widget_pool["dd_session"].text = ""
            widget_pool["dd_admin_sessions"].value = NEW_SESSION_KEY
            widget_pool["txt_admin_atelier"].value = ""
            widget_pool["txt_admin_date"].value = ""
            widget_pool["txt_admin_start_time"].value = ""
            widget_pool["txt_admin_end_time"].value = ""
            widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
            widget_pool["btn_admin_delete"].disabled = True
            widget_pool["btn_admin_save"].content = "Créer"
            widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"
        except Exception as ex:
            widget_pool["status_text"].value = f"Erreur lors de la suppression : {ex}"
            widget_pool["status_text"].color = ft.Colors.RED
        finally:
            db.close()

        await load_data()
        myupdate(page)
        page.pubsub.send_others("refresh")


    async def on_admin_save_session_click(e):
        atelier_val = (widget_pool["txt_admin_atelier"].value or "").strip()
        if not atelier_val:
            widget_pool["status_text"].value = "Veuillez renseigner le nom de l'atelier (*)."
            widget_pool["status_text"].color = ft.Colors.RED
            myupdate(page)
            return

        cap_str = (widget_pool["txt_admin_capacity"].value or "").strip()
        try:
            capacity_val = int(cap_str)
            if capacity_val <= 0:
                raise ValueError()
        except ValueError:
            widget_pool["status_text"].value = "La capacité max doit être un nombre entier positif supérieur à 0."
            widget_pool["status_text"].color = ft.Colors.RED
            myupdate(page)
            return

        date_val = None
        date_str = (widget_pool["txt_admin_date"].value or "").strip()
        if date_str:
            try:
                date_val = datetime.strptime(date_str, "%d/%m/%Y").date()
            except ValueError:
                widget_pool["status_text"].value = "Format de date invalide. Utilisez le calendrier ou le format JJ/MM/AAAA."
                widget_pool["status_text"].color = ft.Colors.RED
                myupdate(page)
                return

        start_time_val = None
        start_time_str = (widget_pool["txt_admin_start_time"].value or "").strip()
        if start_time_str:
            try:
                start_time_val = datetime.strptime(start_time_str, "%H:%M").time()
            except ValueError:
                widget_pool["status_text"].value = "Format d'heure de début invalide (HH:MM)."
                widget_pool["status_text"].color = ft.Colors.RED
                myupdate(page)
                return

        end_time_val = None
        end_time_str = (widget_pool["txt_admin_end_time"].value or "").strip()
        if end_time_str:
            try:
                end_time_val = datetime.strptime(end_time_str, "%H:%M").time()
            except ValueError:
                widget_pool["status_text"].value = "Format d'heure de fin invalide (HH:MM)."
                widget_pool["status_text"].color = ft.Colors.RED
                myupdate(page)
                return

        if start_time_val and end_time_val and start_time_val > end_time_val:
            widget_pool["status_text"].value = "L'heure de début doit être antérieure à l'heure de fin."
            widget_pool["status_text"].color = ft.Colors.RED
            myupdate(page)
            return

        created_session_id = None
        db = SessionLocal()
        try:
            target_session_id = None
            target_action = "create"
            if not widget_pool["dd_admin_sessions"].value or widget_pool["dd_admin_sessions"].value == NEW_SESSION_KEY:
                # Création d'une nouvelle session
                new_sess = crud.create_session(
                    db,
                    schemas.SessionCreate(
                        atelier=atelier_val,
                        date=date_val,
                        start_time=start_time_val,
                        end_time=end_time_val,
                        capacity=capacity_val
                    )
                )
                target_session_id = new_sess.id
                target_action = "create"
                created_session_id = new_sess.id
                widget_pool["status_text"].value = f"Nouvelle session '{atelier_val}' ajoutée avec succès !"
                widget_pool["status_text"].color = ft.Colors.GREEN_700
                widget_pool["dd_session"].value = None
                widget_pool["dd_session"].text = ""
                widget_pool["txt_admin_atelier"].value = ""
                widget_pool["txt_admin_date"].value = ""
                widget_pool["txt_admin_start_time"].value = ""
                widget_pool["txt_admin_end_time"].value = ""
                widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
                widget_pool["dd_admin_sessions"].value = NEW_SESSION_KEY
                widget_pool["btn_admin_delete"].disabled = True
                widget_pool["btn_admin_save"].content = "Créer"
                widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"
            else:
                # Mise à jour d'une session existante
                session_id = int(widget_pool["dd_admin_sessions"].value)

                # Check if some fields are really modified, but Capacity
                old_sess = crud.get_session_by_id(db, session_id)
                old_date = old_sess.date.date() if isinstance(old_sess.date, datetime) else old_sess.date if old_sess else None
                old_start = old_sess.start_time.time() if isinstance(old_sess.start_time, datetime) else old_sess.start_time if old_sess else None
                old_end = old_sess.end_time.time() if isinstance(old_sess.end_time, datetime) else old_sess.end_time if old_sess else None
                old_atelier = (old_sess.atelier or "").strip() if old_sess else ""

                has_other_changes = (
                    old_sess is not None and (
                        old_atelier != atelier_val
                        or old_date != date_val
                        or old_start != start_time_val
                        or old_end != end_time_val
                    )
                )

                updated = crud.update_session(
                    db,
                    session_id=session_id,
                    atelier=atelier_val,
                    date=date_val,
                    start_time=start_time_val,
                    end_time=end_time_val,
                    capacity=capacity_val
                )
                if updated:
                    if has_other_changes:
                        target_session_id = session_id
                        target_action = "modify"
                    widget_pool["status_text"].value = f"Session '{atelier_val}' mise à jour avec succès !"
                    widget_pool["status_text"].color = ft.Colors.GREEN_700
                else:
                    widget_pool["status_text"].value = "Session introuvable pour la mise à jour."
                    widget_pool["status_text"].color = ft.Colors.RED

            if target_session_id:
                crud.create_notifications_for_session(db, target_session_id, action=target_action)
        except Exception as ex:
            widget_pool["status_text"].value = f"Erreur : {ex}"
            widget_pool["status_text"].color = ft.Colors.RED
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

    def on_admin_session_delete_click(e):
        if not widget_pool["dd_admin_sessions"].value or widget_pool["dd_admin_sessions"].value == NEW_SESSION_KEY:
            widget_pool["status_text"].value = "Veuillez sélectionner une session existante à supprimer."
            widget_pool["status_text"].color = ft.Colors.RED
            myupdate(page)
            return

        session_id = int(widget_pool["dd_admin_sessions"].value)
        db = SessionLocal()
        try:
            sess = crud.get_session_by_id(db, session_id)
            if not sess:
                widget_pool["status_text"].value = "Session introuvable."
                widget_pool["status_text"].color = ft.Colors.RED
                myupdate(page)
                return

            regs = crud.get_registrations_by_session(db, session_id)
            nb_regs = len(regs)

            widget_pool["dlg_confirm_content"].value = (
                f"Attention : la suppression de la session '{sess.atelier}' "
                f"effacera aussi définitivement la liste des personnes inscrites ({nb_regs} inscrit(s)).\n\n"
                f"Êtes-vous sûr de vouloir supprimer définitivement cette session ?"
            )
            if widget_pool["dlg_confirm_delete"] in page._dialogs.controls:
                page._remove_dialog(widget_pool["dlg_confirm_delete"])
            page.show_dialog(widget_pool["dlg_confirm_delete"])
        finally:
            db.close()

    def on_cancel_notify(e):
        page.pop_dialog()

    def on_confirm_send_notifications(e):
        page.pop_dialog()
        db = SessionLocal()
        try:
            notifs = crud.get_pending_or_failed_notifications(db)
            mail_tasks = []
            for n in notifs:
                if n.user and n.user.email and n.session and is_session_not_past(n.session):
                    time_str = "Heure à préciser"
                    if n.session.start_time:
                        s_time = n.session.start_time.strftime("%H:%M") if hasattr(n.session.start_time, "strftime") else str(n.session.start_time)
                        if n.session.end_time:
                            e_time = n.session.end_time.strftime("%H:%M") if hasattr(n.session.end_time, "strftime") else str(n.session.end_time)
                            time_str = f"{s_time} - {e_time}"
                        else:
                            time_str = s_time

                    mail_tasks.append({
                        "notif_id": n.id,
                        "action": n.action,
                        "to_email": n.user.email,
                        "prenom": n.user.prenom or "",
                        "nom": n.user.nom or "",
                        "atelier": n.session.atelier or "Atelier de modèle vivant",
                        "date_str": n.session.date.strftime("%d/%m/%Y") if (n.session.date and hasattr(n.session.date, "strftime")) else "Date à préciser",
                        "time_str": time_str,
                        "capacity": n.session.capacity or int(DEFAULT_SESSION_CAPACITY),
                    })
        finally:
            db.close()

        if not mail_tasks:
            widget_pool["status_text"].value = "Aucune notification valide à envoyer."
            widget_pool["status_text"].color = ft.Colors.BLUE_700
            myupdate(page)
            return

        total_to_send = len(mail_tasks)
        widget_pool["status_text"].value = f"Envoi des notifications en cours (0/{total_to_send})..."
        widget_pool["status_text"].color = ft.Colors.BLUE_700
        widget_pool["btn_admin_notify"].disabled = True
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
                        widget_pool["status_text"].value = (
                            f"Envoi des notifications en cours ({sent_count[0]}/{total_to_send})..."
                        )
                        widget_pool["status_text"].color = ft.Colors.BLUE_700
                    else:
                        widget_pool["btn_admin_notify"].disabled = False
                        if failed_count[0] == 0:
                            widget_pool["status_text"].value = (
                                f"Envoi des notifications terminé : {success_count[0]} e-mail(s) envoyé(s) avec succès !"
                            )
                            widget_pool["status_text"].color = ft.Colors.GREEN_700
                        else:
                            widget_pool["status_text"].value = (
                                f"Envoi des notifications terminé : {success_count[0]} envoyé(s), {failed_count[0]} échec(s)."
                            )
                            widget_pool["status_text"].color = ft.Colors.ORANGE_800
                    myupdate(page)
                except Exception:
                    pass

            loop.call_soon_threadsafe(update_ui)

        site_url = os.getenv("SITE_URL") or os.getenv("APP_URL") or "https://atelierblanclannion.com"
        inscription_email = os.getenv("INSCRIPTION_EMAIL") or "inscription@atelierblanclannion.com"
        unsubscribe = os.getenv("SMTP_UNSUBSCRIBE") or f"mailto:{inscription_email}"

        # Load again mail templates (if changed), but only once before loop
        TEMPLATE_MAIL_FILE = Path(__file__).resolve().parent.parent / "data" / "template_mail_session_create.txt"
        subject_template, text_template, html_template = load_templates(TEMPLATE_MAIL_FILE)

        for task in mail_tasks:
            recipient_name = f"{task['prenom']} {task['nom']}".strip()

            action_text = "programmée"
            title = "Nouvelle session d'atelier"
            bg_color = "#e8f5e9"
            border_color = "#4caf50"
            text_color = "#388e3c"
            if task.get("action") == "modify":
                action_text = "modifiée"
                title = "Session d'atelier modifiée"
                bg_color = "#FFE8CC"
                border_color = "#E0A02B"
                text_color = "#C05A00"  # "#9A5B00" more brown
            elif task.get("action") == "delete":
                action_text = "annulée"
                title = "Session d'atelier annulée"
                bg_color = "#FDECEC"
                border_color = "#E57373"
                text_color = "#B71C1C"

            # Variables used in the templates
            values = {
                "recipient_name": recipient_name,
                "action": action_text,  # {programmée, modifiée, annulée}
                "title": title,
                "bg_color": bg_color,
                "border_color": border_color,
                "text_color": text_color,
                "atelier": task["atelier"],
                "date_str": task["date_str"],
                "time_str": task["time_str"],
                "capacity": task["capacity"],
                "site_url": site_url,
                "inscription_email": inscription_email,
                "unsubscribe": unsubscribe,
            }

            # Data escape for HTML (also prevents HTML injection)
            html_values = {
                key: html.escape(str(value), quote=True)
                for key, value in values.items()
            }

            # Apply substitutions
            subject = subject_template.substitute(values)
            text_content = text_template.substitute(values)
            html_content = html_template.substitute(html_values)

            send_mail_async(
                mail_id=task["notif_id"],
                to_emails=task["to_email"],
                subject=subject,
                text_content=text_content,
                html_content=html_content,
                callback=on_mail_sent,
            )


    def on_admin_notify_click(e):
        db = SessionLocal()
        try:
            notifs = [
                n for n in crud.get_pending_or_failed_notifications(db)
                if n.user and n.user.email and n.session and is_session_not_past(n.session)
            ]
            count = len(notifs)
        finally:
            db.close()

        if count == 0:
            widget_pool["status_text"].value = "Aucune notification en attente ou en échec à (r)envoyer."
            widget_pool["status_text"].color = ft.Colors.BLUE_700
            myupdate(page)
            return

        widget_pool["dlg_notify_content"].value = (
            f"Il y a actuellement {count} notification(s) en attente à envoyer.\n\n"
            f"Confirmez-vous l'envoi des e-mails de notification à tous les membres utilisateurs concernés ?"
        )
        if widget_pool["dlg_confirm_notify"] in page._dialogs.controls:
            page._remove_dialog(widget_pool["dlg_confirm_notify"])
        page.show_dialog(widget_pool["dlg_confirm_notify"])


    async def on_toggle_admin(e):
        if not context_pool["is_admin"]:
            client_ip = page.client_ip or "127.0.0.1"
            session_id = page.session.id
            cache_key = (client_ip, session_id)

            now = time.time()
            ip_data = admin_login_attempts.get(client_ip, {"failed_attempts": 0, "locked_until": 0.0})
            entered_pwd = (widget_pool["txt_email"].value or "").strip()
            display_pwd = entered_pwd if entered_pwd else "<vide>"

            # Vérifier si l'adresse IP est actuellement bloquée
            if ip_data.get("locked_until", 0.0) > now:
                remaining_sec = int(ip_data["locked_until"] - now) + 1
                security_logger.warning(
                    f"[ADMIN_AUTH] Tentative de connexion admin REJETÉE (IP {client_ip} bloquée, {remaining_sec}s restantes) - Valeur essayée: '{display_pwd}'"
                )
                widget_pool["status_text"].value = (
                    f"Accès administrateur bloqué (IP {client_ip})."
                )
                widget_pool["status_text"].color = ft.Colors.RED
                myupdate(page)
                return

            # Si la période de pénalité est terminée, réinitialiser le compteur
            if ip_data.get("locked_until", 0.0) > 0 and ip_data["locked_until"] <= now:
                ip_data = {"failed_attempts": 0, "locked_until": 0.0}
                admin_login_attempts[client_ip] = ip_data

            # Mot de passe lu depuis le champ Email (ADMIN_PASSWORD ou API_KEY)
            valid_passwords = [
                p for p in [
                    os.getenv("ADMIN_PASSWORD"),
                    os.getenv("API_KEY"),
                ] if p
            ]
            if admin_auth_cache.get(cache_key) or (entered_pwd and any(constant_time_compare(entered_pwd, p) for p in valid_passwords)):
                # Connexion réussie : réinitialisation des échecs pour cette IP
                admin_login_attempts[client_ip] = {"failed_attempts": 0, "locked_until": 0.0}
                # Mémoriser l'authentification pour ce tuple (IP, session_id)
                admin_auth_cache[cache_key] = True
                security_logger.info(
                    f"[ADMIN_AUTH] Connexion admin RÉUSSIE depuis l'IP {client_ip}, session {session_id}."
                )
                context_pool["is_admin"] = True
                widget_pool["dd_session"].value = None
                widget_pool["dd_session"].text = ""
                widget_pool["txt_email"].value = "" # contain password
                context_pool["autocompleted_email"] = None
                widget_pool["status_text"].value = "Mode administrateur activé."
                widget_pool["status_text"].color = ft.Colors.BLUE_800

                widget_pool["registration_form"].visible = False
                widget_pool["admin_form"].visible = True

                widget_pool["dd_admin_sessions"].value = NEW_SESSION_KEY
                widget_pool["txt_admin_atelier"].value = ""
                widget_pool["txt_admin_date"].value = ""
                widget_pool["txt_admin_start_time"].value = ""
                widget_pool["txt_admin_end_time"].value = ""
                widget_pool["txt_admin_capacity"].value = DEFAULT_SESSION_CAPACITY
                widget_pool["btn_admin_delete"].disabled = True
                widget_pool["btn_admin_save"].content = "Créer"
                widget_pool["btn_admin_save"].tooltip="Cliquer pour créer la session"

                # Forcer la reconstruction des colonnes et tables
                widget_pool["main_tables"].clear()
                widget_pool["wait_tables"].clear()
                widget_pool["tab_scroll_cols"].clear()
                widget_pool["tab_bar"].tabs.clear()
                widget_pool["tab_bar_view"].controls.clear()
                await load_data()
                myupdate(page)
            else:
                await asyncio.sleep(BAD_PASSWD_PENALTY)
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
                    widget_pool["status_text"].value = (
                        f"Mot de passe incorrect. {MAX_FAILED_ATTEMPTS} tentatives échouées : "
                        f"accès administrateur bloqué (IP {client_ip})."
                    )
                    widget_pool["status_text"].color = ft.Colors.RED
                else:
                    admin_login_attempts[client_ip] = {
                        "failed_attempts": current_fails,
                        "locked_until": 0.0
                    }
                    security_logger.warning(
                        f"[ADMIN_AUTH] ÉCHEC connexion admin depuis l'IP {client_ip} (tentative {current_fails}/{MAX_FAILED_ATTEMPTS}). "
                        f"Valeur erronée essayée: '{display_pwd}'"
                    )
                    widget_pool["status_text"].value = (
                        f"Mot de passe administrateur incorrect (email). "
                        f"Tentative {current_fails}/{MAX_FAILED_ATTEMPTS} avant blocage."
                    )
                    widget_pool["status_text"].color = ft.Colors.RED
                myupdate(page)
        else:
            client_ip = page.client_ip or "127.0.0.1"
            security_logger.info(f"[ADMIN_AUTH] Déconnexion du mode admin depuis l'IP {client_ip}.")
            context_pool["is_admin"] = False
            widget_pool["status_text"].value = "Mode administrateur désactivé."
            widget_pool["status_text"].color = ft.Colors.GREY_700

            widget_pool["registration_form"].visible = True
            widget_pool["admin_form"].visible = False

            # Forcer la reconstruction des colonnes et tables
            widget_pool["main_tables"].clear()
            widget_pool["wait_tables"].clear()
            widget_pool["tab_scroll_cols"].clear()
            widget_pool["tab_bar"].tabs.clear()
            widget_pool["tab_bar_view"].controls.clear()
            await load_data()
            myupdate(page)


    # def apply_state_to_widgets():
    #     widget_pool["txt_prenom"].value = "moi" # state["prenom"]
    #     widget_pool["txt_nom"].value = state["nom"]
    #     widget_pool["txt_tel"].value = state["tel"]

    async def build_controls():
        page.controls.clear()

        # Dictionnaires pour stocker les tables principales et d'attente par session_id
        widget_pool["main_tables"] = {}
        widget_pool["wait_tables"] = {}
        widget_pool["wait_containers"] = {}
        widget_pool["tab_scroll_cols"] = {}

        # -- ISOLATED WIDGETS ---

        # Form fields : Email en tête, puis Prénom, puis Nom
        widget_pool["txt_email"] = ft.TextField(
            label="Adresse Email *",
            width=350,
            hint_text="Entrez votre email pour auto-compléter",
            max_length=MAX_STRING_LENGTH,
            counter="",
            # autofocus=True
        )
        widget_pool["txt_email"].on_change = on_email_changed
        widget_pool["txt_email"].on_submit = on_email_changed

        widget_pool["txt_prenom"] = ft.TextField(label="Prénom *", width=350, max_length=MAX_STRING_LENGTH, counter="")
        widget_pool["txt_nom"] = ft.TextField(label="Nom *", width=350, max_length=MAX_STRING_LENGTH, counter="")
        widget_pool["txt_tel"] = ft.TextField(label="Téléphone", width=350, max_length=MAX_STRING_LENGTH, counter="")
        widget_pool["txt_tel"].on_change = on_tel_changed

        widget_pool["dd_session"] = ft.Dropdown(
            label="Session d'atelier *",
            hint_text="Sélectionnez un atelier...",
            width=350,
            options=[],
            filled=True,
            bgcolor=ft.Colors.GREY_200,
        )
        widget_pool["dd_session"].on_select = on_session_changed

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
        widget_pool["dd_admin_sessions"] = ft.Dropdown(
            label="Sélection de la session",
            hint_text=f"Sélectionnez une session ou '{NEW_SESSION_KEY}'...",
            width=350,
            value=NEW_SESSION_KEY,
            options=[]
        )
        widget_pool["dd_admin_sessions"].on_select = on_admin_session_changed
        widget_pool["txt_admin_atelier"] = ft.TextField(
            label="Nom de l'atelier *",
            hint_text="Ex: Pose courte, Pose longue, Portrait...",
            width=350,
            max_length=MAX_STRING_LENGTH,
            counter="",
        )
        widget_pool["txt_admin_date"] = ft.TextField(
            label="Date de l'atelier",
            hint_text="JJ/MM/AAAA",
            width=350,
            height=DEFAULT_WIDGET_HEIGHT,
            max_length=MAX_STRING_LENGTH,
            counter="",
            suffix=ft.IconButton(
                icon=ft.Icons.CALENDAR_MONTH,
                tooltip="Ouvrir le calendrier",
                on_click=on_open_calendar
            )
        )
        widget_pool["txt_admin_start_time"] = ft.TextField(
            label="Début",
            hint_text="HH:MM",
            width=170,
            height=DEFAULT_WIDGET_HEIGHT,
            max_length=MAX_STRING_LENGTH,
            counter="",
            suffix=ft.IconButton(
                icon=ft.Icons.ACCESS_TIME,
                tooltip="Sélectionner l'heure de début",
                on_click=on_open_start_time
            )
        )
        widget_pool["txt_admin_end_time"] = ft.TextField(
            label="Fin",
            hint_text="HH:MM",
            width=170,
            height=DEFAULT_WIDGET_HEIGHT,
            max_length=MAX_STRING_LENGTH,
            counter="",
            suffix=ft.IconButton(
                icon=ft.Icons.ACCESS_TIME,
                tooltip="Sélectionner l'heure de fin",
                on_click=on_open_end_time
            )
        )
        admin_times_row = ft.Row(
            controls=[
                widget_pool["txt_admin_start_time"],
                widget_pool["txt_admin_end_time"],
            ],
            width=350,
            spacing=10,
        )
        widget_pool["txt_admin_capacity"] = ft.TextField(
            label="Capacité max de l'atelier *",
            value=DEFAULT_SESSION_CAPACITY,
            width=350,
            max_length=MAX_STRING_LENGTH,
            counter="",
            keyboard_type=ft.KeyboardType.NUMBER
        )
        btn_admin = ft.TextButton(
            content=admin_link,
            tooltip="Cliquer pour basculer en mode administrateur",
            on_click=on_toggle_admin,
        )
    
        widget_pool["admin_link_exit"] = ft.Text(
            "retour\ninscriptions", # "admin (actif)",
            size=12,
            color=ft.Colors.BLUE_900,
            # weight=ft.FontWeight.BOLD,
            style=ft.TextStyle(decoration=ft.TextDecoration.UNDERLINE),
        )

        btn_admin_exit = ft.TextButton(
            content=widget_pool["admin_link_exit"],
            tooltip="Cliquer pour quitter le mode administrateur",
            on_click=on_toggle_admin,
        )

        actions_row = ft.Row(
            controls=[btn_submit, btn_admin],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
        )

        widget_pool["btn_admin_save"] = ft.Button(
            "Créer",
            icon=ft.Icons.SAVE,
            color=ft.Colors.WHITE,
            bgcolor=ft.Colors.BLUE_800,
            height=45,
            on_click=on_admin_save_session_click,
        )

        widget_pool["btn_admin_notify"] = ft.Button(
            "Notifier",
            icon=ft.Icons.SEND,
            color=ft.Colors.WHITE,
            bgcolor=ft.Colors.TEAL_700,
            height=45,
            tooltip="Envoyer les notifications par mail",
            on_click=on_admin_notify_click,
        )

        widget_pool["btn_admin_delete"] = ft.IconButton(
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
            tooltip="Supprimer la session",
            on_click=on_admin_session_delete_click,
            disabled=True,
        )

        admin_actions_row = ft.Row(
            controls=[widget_pool["btn_admin_save"], widget_pool["btn_admin_notify"], widget_pool["btn_admin_delete"], btn_admin_exit],
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
            spacing=10,
        )

        # Tabs
        widget_pool["tab_bar"] = ft.TabBar(
            scrollable=True,
            tabs=[]
        )
        widget_pool["tab_bar_view"] = ft.TabBarView(
            controls=[],
           height=420,
        )
        widget_pool["tabs_control"] = ft.Tabs(
            length=0,
            selected_index=None,
            animation_duration=200,
            expand=True,
            on_change=on_tabs_changed, # for the python server to know the current tab
            content=ft.Column(
                controls=[
                    widget_pool["tab_bar"],
                    widget_pool["tab_bar_view"],
                ],
                expand=True
            )
        )

        # -- PICKERS ---

        widget_pool["date_picker"] = ft.DatePicker(
            on_change=on_date_picked,
            first_date=datetime(2025, 1, 1),
            last_date=datetime(2040, 12, 31),
            confirm_text="Valider",
            cancel_text="Annuler",
            help_text="Sélectionner la date de l'atelier"
        )
        widget_pool["start_time_picker"] = ft.TimePicker(
            confirm_text="Valider",
            cancel_text="Annuler",
            help_text="Sélectionner l'heure de début",
            on_change=on_start_time_picked,
        )
        widget_pool["end_time_picker"] = ft.TimePicker(
            confirm_text="Valider",
            cancel_text="Annuler",
            help_text="Sélectionner l'heure de fin",
            on_change=on_end_time_picked,
        )

        # Dialogue de confirmation pour la suppression de session
        widget_pool["dlg_confirm_content"] = ft.Text("", size=14)

        widget_pool["dlg_confirm_delete"] = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=ft.Colors.RED_700, size=28),
                ft.Text("Supprimer la session", weight=ft.FontWeight.BOLD),
            ], spacing=10),
            content=widget_pool["dlg_confirm_content"],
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

        # Dialogue de confirmation pour l'envoi des notifications
        widget_pool["dlg_notify_content"] = ft.Text("", size=14)

        widget_pool["dlg_confirm_notify"] = ft.AlertDialog(
            modal=True,
            title=ft.Row([
                ft.Icon(ft.Icons.FORWARD_TO_INBOX, color=ft.Colors.TEAL_700, size=28),
                ft.Text("Notifier les membres", weight=ft.FontWeight.BOLD),
            ], spacing=10),
            content=widget_pool["dlg_notify_content"],
            actions=[
                ft.TextButton("Annuler", on_click=on_cancel_notify),
                ft.Button(
                    "Envoyer les notifications",
                    color=ft.Colors.WHITE,
                    bgcolor=ft.Colors.TEAL_700,
                    on_click=on_confirm_send_notifications,
                ),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )


        # -- COMPOUND OBJETS ---

        # En-tête avec titre "Atelier Blanc" et sous-titre "Modèle vivant"
        header_section = ft.Column([
            ft.Row([
                ft.Icon(ft.Icons.PALETTE, size=38, color=ft.Colors.BLUE_900),
                ft.Text("Atelier Blanc", theme_style=ft.TextThemeStyle.HEADLINE_LARGE, weight=ft.FontWeight.BOLD, color=ft.Colors.BLUE_900),
            ], alignment=ft.MainAxisAlignment.START, spacing=12),
            ft.Text("Modèle vivant", theme_style=ft.TextThemeStyle.TITLE_LARGE, italic=True, color=ft.Colors.GREY_800),
        ], spacing=4)

        # Formulaire d'inscription : Email -> Prénom -> Nom -> Téléphone -> Session (mode normal)
        widget_pool["registration_form"] = ft.Column([
            ft.Text("Formulaire d'inscription", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
            widget_pool["dd_session"],
            widget_pool["txt_email"],
            widget_pool["txt_prenom"],
            widget_pool["txt_nom"],
            widget_pool["txt_tel"],
            actions_row,
        ], spacing=12, visible=True)

        # Formulaire de gestion des sessions (mode administrateur seulement)
        widget_pool["admin_form"] = ft.Column([
            ft.Text("Gestion des sessions", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
            widget_pool["dd_admin_sessions"],
            widget_pool["txt_admin_atelier"],
            widget_pool["txt_admin_date"],
            admin_times_row,
            widget_pool["txt_admin_capacity"],
            admin_actions_row,
        ], spacing=12, visible=False)

        # Message feedback
        widget_pool["status_text"] = ft.Text(value="", color=ft.Colors.GREEN_700, weight=ft.FontWeight.BOLD)

        # Section formulaire contenant le formulaire actif et le texte de statut
        form_section = ft.Column([
            widget_pool["registration_form"],
            widget_pool["admin_form"],
            widget_pool["status_text"],
        ], spacing=8)

        # Charger les données et construire les onglets/tables avant l'affichage
        await load_data()
        # Liste des inscrits par atelier
        tables_section = ft.Column([
            ft.Text("Inscrits par Atelier", theme_style=ft.TextThemeStyle.TITLE_LARGE, weight=ft.FontWeight.BOLD),
            widget_pool["tabs_control"]
        ], spacing=12, key="tables_section")

        # The main column view
        widget_pool["main_column"] = ft.Column([
            header_section,
            ft.Divider(color=ft.Colors.BLUE_200, thickness=2),
            form_section,
            ft.Divider(),
            tables_section,
        ], spacing=15)

        page.add(widget_pool["main_column"])
        myupdate(page)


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


    # Gestion de la déconnexion et reconnexion éventuelle de la page
    async def on_page_disconnect(e):
        # on_disconnect ne signifie pas nécessairement que la session est détruite.
        # Flet conserve la session pendant un délai configurable afin de permettre une reconnexion.
        # 'on_close' intervient lorsque cette session expire.
        try:
            page.pubsub.unsubscribe_all()
        except Exception:
            pass

        try:
            ip = page.client_ip or "127.0.0.1"
            security_logger.info(f"[DISCONNECTION] Client déconnecté : (IP: {ip} - session {page.session.id})")
        except Exception:
            pass

        state["prenom"] = widget_pool["txt_prenom"].value
        state["nom"] = widget_pool["txt_nom"].value
        state["tel"] = format_phone_number(widget_pool["txt_tel"].value)
        #print("State:", state)

        # page.session.close()

        # Reset form inputs
        # TODO Prevents GUI desynchronization issue (unknown cause)
        # by emptying widgets
        # These lines don't work if placed in on_page_connect()
        widget_pool["dd_session"].value = None
        widget_pool["dd_session"].text = ""
        widget_pool["txt_email"].value = ""
        widget_pool["txt_prenom"].value = ""
        widget_pool["txt_nom"].value = ""
        widget_pool["txt_tel"].value = ""
        context_pool["real_telephone"] = None
        widget_pool["status_text"].value = ""
        context_pool["autocompleted_email"] = None
        context_pool["is_admin"] = False

        widget_pool["main_tables"].clear()
        widget_pool["wait_tables"].clear()
        widget_pool["wait_containers"].clear()
        widget_pool["tab_scroll_cols"].clear()
        widget_pool["tab_bar"].tabs.clear()
        widget_pool["tab_bar_view"].controls.clear()

    async def on_page_close(e):
        # 'on_close' intervient lorsque cette session expire.
        try:
            ip = page.client_ip or "127.0.0.1"
            session_id = page.session.id
            cache_key = (ip, session_id)
            # Purger le cache d'authentification admin pour ce tuple (IP, session_id)
            if cache_key in admin_auth_cache:
                del admin_auth_cache[cache_key]
                security_logger.info(
                    f"[ADMIN_AUTH] Session expirée - cache admin purgé pour IP {ip}, session {session_id}."
                )
            security_logger.info(f"[CLOSE] Client fermé : (IP: {ip} - session {session_id})")
        except Exception:
            pass

    async def on_page_connect(e):
        # Reconnexion d'un client à une session existante
        # 'main(page)' n'est appelé que lors de la création initiale de la session
        try:
            # Petite pause pour laisser le réseau/WebSocket Android se stabiliser au réveil
            await asyncio.sleep(0.3)

            ip = page.client_ip or "127.0.0.1"
            security_logger.info(f"[RECONNECTION] Client reconnecté : (IP: {ip} - session {page.session.id})")

            # page.remove(widget_pool["main_column"])
            # page.overlay.clear() # Élimine les résidus de widgets masqués (popups, datepickers) qui bloquent souvent l'interface
            # page.clean()
            # page.add(widget_pool["main_column"])
            
            page.theme_mode = ft.ThemeMode.LIGHT # mandatory workaround to force page reconstruction
            await build_controls() # includes page.controls.clear() & load_data() & page.add()
            # await load_data()

            # apply_state_to_widgets()
            page.pubsub.subscribe(on_broadcast)
            myupdate(page)

            # root = widget_pool["main_column"]
            # if root.page is not None:
            #     root.update()
        except Exception:
            pass


    # Here we build page
    ####################
    await build_controls() # includes load_data()
    page.pubsub.subscribe(on_broadcast)
    page.on_connect = on_page_connect
    page.on_disconnect = on_page_disconnect
    page.on_close = on_page_close
