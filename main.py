"""Entry point for the `pennywise` command."""

import typer

from app.cli.autosync import sync_around
from app.cli.problems import PennywiseGroup
from app.commands.account import account_app
from app.commands.assign import assign_money
from app.commands.category import category_app
from app.commands.close import close
from app.commands.dashboard import dashboard
from app.commands.db import db_app
from app.commands.envelope import envelope_app
from app.commands.goal import goal_app
from app.commands.graph import graph_app
from app.commands.income import income_app
from app.commands.invest import invest_app
from app.commands.mail import mail_app
from app.commands.plan import plan_app
from app.commands.savings import savings
from app.commands.subs import subs_app
from app.commands.sync import sync_app
from app.commands.tag import tag_app
from app.commands.tx import tx_app
from app.commands.web import web

cli = typer.Typer(cls=PennywiseGroup, no_args_is_help=True, pretty_exceptions_show_locals=False)
cli.callback()(sync_around)
cli.add_typer(db_app, name="db")
cli.add_typer(subs_app, name="subs")
cli.add_typer(plan_app, name="plan")
cli.add_typer(tx_app, name="tx")
cli.add_typer(tag_app, name="tag")
cli.add_typer(account_app, name="account")
cli.add_typer(category_app, name="category")
cli.add_typer(invest_app, name="invest")
cli.add_typer(goal_app, name="goal")
cli.add_typer(income_app, name="income")
cli.add_typer(envelope_app, name="envelope")
cli.add_typer(graph_app, name="graph")
cli.add_typer(mail_app, name="mail")
cli.add_typer(sync_app, name="sync")
cli.command("dashboard")(dashboard)
cli.command("savings")(savings)
cli.command("close")(close)
cli.command("assign")(assign_money)
cli.command("web")(web)


if __name__ == "__main__":
    cli()
