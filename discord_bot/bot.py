import os
import sys

import discord
from discord import app_commands
from discord.ext import commands

from discord_bot.api_client import PilotAPIClient, PilotAPIError

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _trim(text, limit=1000):
    s = str(text or "").strip()
    return s if len(s) <= limit else s[: limit - 3] + "..."


class TeamActionsView(discord.ui.View):
    """Interactive buttons attached to generated/analyzed teams."""

    def __init__(self, api: PilotAPIClient, fmt: str, team_data: dict, user_id: str, username: str, guild_id: str = ""):
        super().__init__(timeout=300)
        self.api = api
        self.fmt = fmt
        self.team_data = team_data or {}
        self.user_id = str(user_id)
        self.username = username
        self.guild_id = str(guild_id or "")

    @discord.ui.button(label="Copy Showdown", style=discord.ButtonStyle.primary, emoji="📋")
    async def copy_paste(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            self.api.authorize("my-teams", interaction.user.id, str(interaction.guild_id or ""))
        except PilotAPIError as e:
            await interaction.response.send_message(f"⛔ {e}", ephemeral=True)
            return
        paste = self.team_data.get("showdown_paste") or ""
        await interaction.response.send_message(f"```\n{_trim(paste, 1900)}\n```", ephemeral=True)

    @discord.ui.button(label="Save Team", style=discord.ButtonStyle.success, emoji="💾")
    async def save_team(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            team_list = self.team_data.get("pokemon") or self.team_data.get("team") or []
            res = self.api.save_user_team(
                user_id=interaction.user.id,
                username=interaction.user.name,
                guild_id=str(interaction.guild_id or ""),
                name=self.team_data.get("name") or f"Discord {self.fmt.upper()} Team",
                format_id=self.fmt,
                team=team_list,
            )
            await interaction.response.send_message(f"Saved **{res['team']['name']}** (`#{res['team']['id']}`) to your PokémonPilot account!", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Could not save team: {e}", ephemeral=True)

    @discord.ui.button(label="Analyze", style=discord.ButtonStyle.secondary, emoji="🔎")
    async def analyze_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        try:
            paste = self.team_data.get("showdown_paste") or ""
            res = self.api.analyze_my_team(self.fmt, paste)
            sc = res.get("scores", {})
            msg = (
                f"**Team Analysis ({self.fmt})**\n"
                f"Combined: **{sc.get('combined', {}).get('score', 0)}** · Defense: {sc.get('defensive', {}).get('score', 0)} · Offense: {sc.get('offensive', {}).get('score', 0)} · Speed: {sc.get('speed', 0)}\n"
                f"Uncovered Defense: {', '.join(res.get('uncovered_defensive') or ['None'])}\n"
                f"Legal: {'✅ Yes' if res.get('validation', {}).get('valid') else '⚠️ Check issues'}"
            )
            await interaction.followup.send(msg, ephemeral=True)
        except PilotAPIError as e:
            await interaction.followup.send(f"Analysis failed: {e}", ephemeral=True)

    @discord.ui.button(label="Improve", style=discord.ButtonStyle.secondary, emoji="✨")
    async def improve_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        try:
            res = self.api.improve_team(self.fmt, self.team_data.get("showdown_paste") or "", mode="minimal")
            await interaction.followup.send(
                f"**Improved ({res['before_scores']['combined']['score']} → {res['after_scores']['combined']['score']})**\n```\n{_trim(res['showdown_paste'], 1700)}\n```",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.followup.send(f"Improvement failed: {e}", ephemeral=True)

    @discord.ui.button(label="Counter Team", style=discord.ButtonStyle.danger, emoji="🛡")
    async def counter_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        try:
            targets = [m.get("species") or m.get("name") for m in (self.team_data.get("pokemon") or self.team_data.get("team") or []) if isinstance(m, dict)]
            res = self.api.counter_teams(self.fmt, targets[:6])
            bal = res["approaches"][1]
            await interaction.followup.send(
                f"**{bal['title']}** (Score {bal['scores']['combined']['score']})\n```\n{_trim(bal['showdown_paste'], 1700)}\n```",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.followup.send(f"Counter generation failed: {e}", ephemeral=True)


class AccountActionsView(discord.ui.View):
    def __init__(self, api: PilotAPIClient, link_url: str):
        super().__init__(timeout=180)
        if link_url:
            self.add_item(discord.ui.Button(label="Link Website Account (OAuth2)", url=link_url, style=discord.ButtonStyle.link, emoji="🔗"))
        self.api = api

    @discord.ui.button(label="Sync Now", style=discord.ButtonStyle.primary, emoji="↻")
    async def sync_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            acc = self.api.sync_account(interaction.user.id)
            await interaction.response.send_message(
                f"Synced! Teams: **{acc['saved_teams_count']}** · Replays: **{acc['replays_count']}** · Last sync: `{acc['last_sync_at']}`",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.response.send_message(f"Sync failed: {e}", ephemeral=True)

    @discord.ui.button(label="Unlink", style=discord.ButtonStyle.danger, emoji="⛓")
    async def unlink_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            acc = self.api.unlink_account(interaction.user.id, revoke=False)
            await interaction.response.send_message(
                f"Account unlinked (`{acc['link_status']}`). Both accounts' saved data remain preserved.",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.response.send_message(f"Unlink failed: {e}", ephemeral=True)


class PilotBot(commands.Bot):
    def __init__(self, api_client: PilotAPIClient | None = None):
        intents = discord.Intents.default()  # Minimum required intents (no privileged MESSAGE_CONTENT)
        super().__init__(command_prefix="!", intents=intents)
        self.api = api_client or PilotAPIClient()

    async def setup_hook(self):
        await self.tree.sync()
        try:
            health = self.api.health_check()
            print(
                f"[PokémonPilot Bot] API connected | api_key={health.get('api_key_configured')} "
                f"| passkey={health.get('passkey_configured')} | oauth={health.get('oauth_configured')}",
                flush=True,
            )
        except Exception as exc:
            print(f"[PokémonPilot Bot] WARNING: Could not reach API at {self.api.base_url}: {exc}", flush=True)

    async def guard(self, interaction: discord.Interaction, command_name: str) -> bool:
        """Server-side authorization + per-user/per-server rate limit check via shared API."""
        role_ids = [str(r.id) for r in getattr(interaction.user, "roles", [])]
        is_admin = bool(getattr(interaction.user, "guild_permissions", None) and interaction.user.guild_permissions.administrator)
        try:
            self.api.authorize(
                command=command_name,
                user_id=interaction.user.id,
                guild_id=str(interaction.guild_id or ""),
                role_ids=role_ids,
                channel_id=str(interaction.channel_id or ""),
                is_admin=is_admin,
            )
            return True
        except PilotAPIError as e:
            if interaction.response.is_done():
                await interaction.followup.send(f"⛔ {e}", ephemeral=True)
            else:
                await interaction.response.send_message(f"⛔ {e}", ephemeral=True)
            return False


def build_bot(api_client: PilotAPIClient | None = None) -> PilotBot:
    bot = PilotBot(api_client=api_client)
    web_base = os.environ.get("POKEMONPILOT_API_URL", "https://pokemonpilot.onrender.com").rstrip("/")

    # --- One-Time Passkey Access Verification (Always Ephemeral & Private!) ---
    @bot.tree.command(name="verify", description="Activate your one-time PokémonPilot access with your passkey (private)")
    @app_commands.describe(passkey="Your private PokémonPilot access passkey (case-insensitive)")
    async def verify_cmd(interaction: discord.Interaction, passkey: str):
        # Always respond privately (ephemeral) and NEVER echo the submitted passkey!
        try:
            res = bot.api.verify_passkey(
                user_id=interaction.user.id,
                passkey=passkey,
                username=interaction.user.name,
                guild_id=str(interaction.guild_id or ""),
            )
            msg = res.get("message") or "Access verified! You can now use all PokémonPilot commands."
            await interaction.response.send_message(f"✅ {msg}", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"⛔ {e}", ephemeral=True)

    # --- Core Competitive Commands ---
    @bot.tree.command(name="team-build", description="Generate a legal competitive Pokémon team via PokémonPilot")
    @app_commands.describe(format="Format ID (e.g. gen9ou, gen9nationaldex)", playstyle="Playstyle (any, balanced, hyper_offense, stall)", include="Comma-separated required Pokémon", exclude="Comma-separated excluded Pokémon")
    async def team_build(interaction: discord.Interaction, format: str = "gen9ou", playstyle: str = "any", include: str = "", exclude: str = ""):
        if not await bot.guard(interaction, "team-build"):
            return
        await interaction.response.defer()
        try:
            inc = [x.strip() for x in include.split(",") if x.strip()]
            exc = [x.strip() for x in exclude.split(",") if x.strip()]
            res = bot.api.generate_team(format, playstyle, inc, exc, count=1)
            team = (res.get("teams") or [{}])[0]
            if not team:
                await interaction.followup.send("No legal team could be generated with those constraints.")
                return
            embed = discord.Embed(title=f"⚡ {team.get('name', 'Generated Team')}", description=f"Format: **{format}** · Playstyle: **{playstyle}**", color=0x2563EB)
            mons = team.get("pokemon") or []
            names = ", ".join(m.get("name") or m.get("species", "") for m in mons)
            embed.add_field(name="Pokémon", value=names or "—", inline=False)
            embed.add_field(name="Score", value=str(team.get("scores", {}).get("combined", {}).get("score", "N/A")), inline=True)
            role_lines = [f"• **{m.get('name') or m.get('species')}**: {m.get('role') or 'Core'}" for m in mons[:6]]
            if role_lines:
                embed.add_field(name="Roles", value=_trim("\n".join(role_lines), 900), inline=False)
            paste_text = team.get("showdown_paste") or ""
            if paste_text:
                try:
                    pp = bot.api.create_pokepaste(paste_text, title=team.get("name", "PokémonPilot Team"), author="PokémonPilot")
                    if pp.get("url"):
                        embed.add_field(name="PokéPaste (Author: PokémonPilot)", value=pp["url"], inline=False)
                except PilotAPIError:
                    pass
            view = TeamActionsView(bot.api, format, team, str(interaction.user.id), interaction.user.name, str(interaction.guild_id or ""))
            await interaction.followup.send(embed=embed, view=view)
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="team-analyze", description="Analyze a Pokémon Showdown team paste")
    async def team_analyze(interaction: discord.Interaction, paste: str, format: str = "gen9ou"):
        if not await bot.guard(interaction, "team-analyze"):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            res = bot.api.analyze_my_team(format, paste)
            sc = res.get("scores", {})
            embed = discord.Embed(title=f"Team Analysis — {format}", color=0x0EA5E9)
            embed.add_field(name="Scores", value=f"Combined **{sc.get('combined',{}).get('score',0)}** · Def {sc.get('defensive',{}).get('score',0)} · Off {sc.get('offensive',{}).get('score',0)} · Spe {sc.get('speed',0)}", inline=False)
            embed.add_field(name="Uncovered Defense", value=", ".join(res.get("uncovered_defensive") or ["None"]), inline=False)
            embed.add_field(name="Legality", value="✅ Legal" if res.get("validation", {}).get("valid") else _trim("; ".join(res.get("validation", {}).get("errors") or ["Check team rules"]), 500), inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="improve-team", description="Improve a team (minimal, balanced, or rebuild)")
    async def improve_team(interaction: discord.Interaction, paste: str, format: str = "gen9ou", mode: str = "minimal"):
        if not await bot.guard(interaction, "improve-team"):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            res = bot.api.improve_team(format, paste, mode=mode)
            changes = "\n".join(f"• {c['original_set']} → **{c['improved_set']}**: {c['reason']}" for c in (res.get("changes") or [])[:5])
            await interaction.followup.send(
                f"**Improved ({mode})**: {res['before_scores']['combined']['score']} → **{res['after_scores']['combined']['score']}**\n{_trim(changes, 800)}\n```\n{_trim(res['showdown_paste'], 1000)}\n```",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="counter-team", description="Build 3 counter team approaches against opponent Pokémon")
    async def counter_team(interaction: discord.Interaction, opponent_pokemon: str, format: str = "gen9ou"):
        if not await bot.guard(interaction, "counter-team"):
            return
        await interaction.response.defer()
        try:
            targets = [x.strip() for x in opponent_pokemon.split(",") if x.strip()]
            res = bot.api.counter_teams(format, targets)
            embed = discord.Embed(title=f"🛡 Counter Teams vs {', '.join(targets[:4])}", description=res.get("disclaimer", ""), color=0x10B981)
            for ap in res.get("approaches") or []:
                mons = ", ".join(m["species"] for m in ap["team"])
                embed.add_field(name=f"{ap['title']} ({ap['scores']['combined']['score']})", value=f"{mons}\nWeak: {', '.join(ap['remaining_weaknesses']) or 'None'}", inline=False)
            await interaction.followup.send(embed=embed)
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="replay-analyze", description="Analyze a public Pokémon Showdown replay URL or ID")
    async def replay_analyze(interaction: discord.Interaction, replay_url: str, player_name: str = ""):
        if not await bot.guard(interaction, "replay-analyze"):
            return
        await interaction.response.defer()
        try:
            res = bot.api.analyze_replay(url_or_id=replay_url, player_name=player_name)
            ov = res["overview"]
            out = res["outcome"]
            embed = discord.Embed(title=f"📊 {ov['player_name']} vs {ov['opponent_name']} ({ov['format_label']})", description=f"**{ov['result'].upper()}** in {ov['turns_count']} turns · Score **{ov['performance_score']}/100**", color=0xF59E0B)
            embed.add_field(name="Main Reason", value=_trim(out.get("main_reason", ""), 500), inline=False)
            tps = "\n".join(f"• T{tp['turn']}: {tp['summary']}" for tp in (out.get("turning_points") or [])[:3])
            embed.add_field(name="Key Turning Points", value=_trim(tps or "—", 500), inline=False)
            opp_names = ", ".join(m["species"] for m in (res.get("opponent_reconstruction", {}).get("pokemon") or []))
            embed.add_field(name="Opponent Revealed", value=opp_names or "—", inline=False)
            await interaction.followup.send(embed=embed)
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="damage-calc", description="Calculate exact move damage using @smogon/calc")
    async def damage_calc(interaction: discord.Interaction, attacker: str, defender: str, move: str, gen: int = 9):
        if not await bot.guard(interaction, "damage-calc"):
            return
        await interaction.response.defer()
        try:
            res = bot.api.calc_damage({"species": attacker}, {"species": defender}, [move], gen=gen)
            row = (res.get("results") or [{}])[0]
            embed = discord.Embed(title=f"🧮 {attacker} → {defender}", color=0xEF4444)
            embed.add_field(name=move, value=f"**{row.get('minPercent',0):.1f}% – {row.get('maxPercent',0):.1f}%**\n{row.get('koChance','')}", inline=False)
            await interaction.followup.send(embed=embed)
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="formats", description="Browse verified Pokémon Showdown formats & rules")
    async def formats_cmd(interaction: discord.Interaction, search: str = ""):
        if not await bot.guard(interaction, "formats"):
            return
        try:
            res = bot.api.list_formats(q=search)
            items = (res.get("formats") or [])[:12]
            lines = "\n".join(f"• `{f['id']}` — **{f['name']}** ({', '.join((f.get('rules') or {}).get('ruleSummary', [])[:4])})" for f in items)
            await interaction.response.send_message(_trim(lines or "No matching formats found.", 1900), ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    def _format_showdown_paste(team_list):
        blocks = []
        for p in team_list or []:
            sp = str(p.get("species") or p.get("name") or "").strip()
            if not sp:
                continue
            item = str(p.get("item") or "").strip()
            head = f"{sp} @ {item}" if item else sp
            lines = [head]
            if p.get("ability"):
                lines.append(f"Ability: {p['ability']}")
            if p.get("teraType") or p.get("tera"):
                lines.append(f"Tera Type: {p.get('teraType') or p.get('tera')}")
            evs = p.get("evs") or {}
            if isinstance(evs, dict) and any(int(v or 0) > 0 for v in evs.values()):
                ev_map = [("hp", "HP"), ("atk", "Atk"), ("def", "Def"), ("spa", "SpA"), ("spd", "SpD"), ("spe", "Spe")]
                parts = [f"{int(evs.get(k, 0) or 0)} {lbl}" for k, lbl in ev_map if int(evs.get(k, 0) or 0) > 0]
                if parts:
                    lines.append("EVs: " + " / ".join(parts))
            if p.get("nature"):
                lines.append(f"{p['nature']} Nature")
            for mv in (p.get("moves") or [])[:4]:
                if str(mv or "").strip():
                    lines.append(f"- {str(mv).strip()}")
            blocks.append("\n".join(lines))
        return "\n\n".join(blocks)

    @bot.tree.command(name="pokemon", description="Show top Smogon items, abilities, moves & spreads for a Pokémon")
    async def pokemon_cmd(interaction: discord.Interaction, name: str, format: str = "gen9ou"):
        if not await bot.guard(interaction, "pokemon"):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            info = bot.api.get_pokemon_info(format, name)
            embed = discord.Embed(title=f"📊 {name} — {format}", color=0x38BDF8)
            items = ", ".join(f"{x['name']} ({x['pct']}%)" for x in (info.get("items") or [])[:5])
            abils = ", ".join(f"{x['name']} ({x.get('pct', 0)}%)" for x in (info.get("abilities") or [])[:3])
            moves = ", ".join(f"{x['name']} ({x['pct']}%)" for x in (info.get("moves") or [])[:8])
            spreads = "\n".join(f"• {x['label']} ({x['pct']}%)" for x in (info.get("spreads") or [])[:3])
            teras = ", ".join(f"{x['name']} ({x['pct']}%)" for x in (info.get("tera_types") or [])[:4])
            embed.add_field(name="Top Items", value=items or "No usage data", inline=False)
            embed.add_field(name="Abilities", value=abils or "—", inline=False)
            embed.add_field(name="Common Moves", value=moves or "—", inline=False)
            if spreads:
                embed.add_field(name="Popular Spreads", value=spreads, inline=False)
            if teras:
                embed.add_field(name="Tera Types", value=teras, inline=False)
            embed.set_footer(text=f"Build full sets at {web_base}/team")
            await interaction.followup.send(embed=embed, ephemeral=True)
        except PilotAPIError as e:
            await interaction.followup.send(f"Could not fetch stats for **{name}** in `{format}`: {e}\nOpen Team Builder: {web_base}/team", ephemeral=True)

    @bot.tree.command(name="import-pokepaste", description="Import a public pokepast.es link straight into your saved teams")
    async def import_pokepaste_cmd(interaction: discord.Interaction, url: str, name: str = "Imported PokéPaste", format: str = "gen9ou"):
        if not await bot.guard(interaction, "import-pokepaste"):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            imp = bot.api.import_pokepaste(url, format_id=format)
            saved = bot.api.save_user_team(
                user_id=interaction.user.id,
                username=interaction.user.name,
                guild_id=str(interaction.guild_id or ""),
                name=name,
                format_id=format,
                team=imp.get("team") or [],
            )
            mons = ", ".join(m.get("species") or m.get("name", "") for m in (imp.get("team") or []))
            await interaction.followup.send(
                f"✅ Imported **{saved['team']['name']}** (`#{saved['team']['id']}`, {imp.get('count', 0)} Pokémon) into `{format}`!\n{mons}",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.followup.send(f"Import failed: {e}", ephemeral=True)

    @bot.tree.command(name="my-teams", description="View your saved PokémonPilot teams")
    async def my_teams(interaction: discord.Interaction):
        if not await bot.guard(interaction, "my-teams"):
            return
        try:
            res = bot.api.list_user_teams(interaction.user.id)
            teams = res.get("teams") or []
            if not teams:
                await interaction.response.send_message("No saved teams yet. Use `/team-build` and click **Save Team**!", ephemeral=True)
                return
            lines = "\n".join(f"• `#{t['id']}` **{t['name']}** (`{t['format']}`) — {t['count']}/6" for t in teams[:15])
            await interaction.response.send_message(f"**Your Saved Teams ({len(teams)})**\n{lines}", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="import-team", description="Import and save a Showdown team paste")
    async def import_team(interaction: discord.Interaction, name: str, format: str, paste: str):
        if not await bot.guard(interaction, "import-team"):
            return
        try:
            an = bot.api.analyze_my_team(format, paste)
            res = bot.api.save_user_team(interaction.user.id, name, format, an["pokemon"], username=interaction.user.name, guild_id=str(interaction.guild_id or ""))
            await interaction.response.send_message(f"Imported **{res['team']['name']}** (`#{res['team']['id']}`) into `{format}`!", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="export-team", description="Export one of your saved teams as Showdown paste + PokéPaste link")
    async def export_team(interaction: discord.Interaction, team_id: int):
        if not await bot.guard(interaction, "export-team"):
            return
        await interaction.response.defer(ephemeral=True)
        try:
            res = bot.api.get_team_detail(team_id, user_id=interaction.user.id)
            paste = _format_showdown_paste(res.get("team") or [])
            pp_url = ""
            if paste:
                try:
                    pp = bot.api.create_pokepaste(paste, title=res.get("name") or "PokémonPilot Team", author="PokémonPilot")
                    pp_url = pp.get("url") or ""
                except PilotAPIError:
                    pass
            msg = f"**{res.get('name')}** (`{res.get('format')}`)"
            if pp_url:
                msg += f"\nPokéPaste (Author: PokémonPilot): {pp_url}"
            msg += f"\n```\n{_trim(paste, 1650)}\n```"
            await interaction.followup.send(msg, ephemeral=True)
        except PilotAPIError as e:
            await interaction.followup.send(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="status", description="Check PokémonPilot API, passkey, and format registry status")
    async def status_cmd(interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        try:
            health = bot.api.health_check()
            fmts = bot.api.list_formats()
            embed = discord.Embed(title="🩺 PokémonPilot Bot Status", color=0x10B981)
            embed.add_field(name="API Connection", value="✅ Online", inline=True)
            embed.add_field(name="Verified Formats", value=str(fmts.get("totalFormats", "?")), inline=True)
            embed.add_field(name="API Key Configured", value="✅ Yes" if health.get("api_key_configured") else "⚠️ Unset", inline=True)
            embed.add_field(name="Passkey Configured", value="✅ Yes" if health.get("passkey_configured") else "⚠️ Unset", inline=True)
            embed.add_field(name="OAuth2 Configured", value="✅ Yes" if health.get("oauth_configured") else "⚠️ Unset", inline=True)
            embed.add_field(name="Website", value=web_base, inline=False)
            await interaction.followup.send(embed=embed, ephemeral=True)
        except PilotAPIError as e:
            await interaction.followup.send(f"❌ API unreachable at `{web_base}`: {e}", ephemeral=True)

    @bot.tree.command(name="account", description="View Discord-only or linked PokémonPilot website account status")
    async def account_cmd(interaction: discord.Interaction):
        if not await bot.guard(interaction, "account"):
            return
        try:
            acc = bot.api.account_status(interaction.user.id, interaction.user.name)
            embed = discord.Embed(title="👤 PokémonPilot Account", color=0x6366F1)
            embed.add_field(name="Status", value=f"`{acc['link_status']}`", inline=True)
            embed.add_field(name="Saved Teams", value=str(acc["saved_teams_count"]), inline=True)
            embed.add_field(name="Replays", value=str(acc["replays_count"]), inline=True)
            link_url = f"{web_base}/auth/discord/login?discord_user_id={interaction.user.id}"
            await interaction.response.send_message(embed=embed, view=AccountActionsView(bot.api, link_url), ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="settings", description="Update your default PokémonPilot format or playstyle")
    async def settings_cmd(interaction: discord.Interaction, default_format: str = "gen9ou", default_playstyle: str = "any"):
        if not await bot.guard(interaction, "settings"):
            return
        try:
            acc = bot.api.update_preferences(interaction.user.id, {"default_format": default_format, "default_playstyle": default_playstyle})
            await interaction.response.send_message(f"Preferences updated: `{acc['preferences']}`", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="help", description="List PokémonPilot commands and onboarding guide")
    async def help_cmd(interaction: discord.Interaction):
        text = (
            "**PokémonPilot Bot Commands**\n"
            "• First time here? Run `/verify` with your private passkey to activate access (one-time setup).\n"
            "• `/team-build`, `/team-analyze`, `/improve-team`, `/counter-team`\n"
            "• `/replay-analyze`, `/damage-calc`, `/pokemon`, `/formats`, `/status`\n"
            "• `/my-teams`, `/import-team`, `/import-pokepaste`, `/export-team`, `/account`, `/settings`\n"
            "• Admin: `/server-settings`, `/server-roles`, `/server-commands`, `/server-info`\n"
            f"Website: {web_base}"
        )
        await interaction.response.send_message(text, ephemeral=True)

    # --- Server Admin Commands (Verified Access + Server-Side Admin Permission Required!) ---
    def _is_guild_admin(interaction: discord.Interaction) -> bool:
        return bool(interaction.guild and interaction.user.guild_permissions.administrator)

    @bot.tree.command(name="server-settings", description="Admin: set server mode (public/private), default format, or owner lock")
    async def server_settings(interaction: discord.Interaction, mode: str = "public", default_format: str = "gen9ou", owner_restricted: bool = False):
        if not await bot.guard(interaction, "server-settings"):
            return
        if not _is_guild_admin(interaction):
            await interaction.response.send_message("⛔ Administrator permission required.", ephemeral=True)
            return
        try:
            cfg = bot.api.update_guild_config(str(interaction.guild_id), {"mode": mode, "default_format": default_format, "owner_restricted": owner_restricted}, interaction.user.id, is_admin=True)
            await interaction.response.send_message(f"Updated server config: mode=`{cfg['mode']}`, default_format=`{cfg['default_format']}`, restricted=`{cfg['owner_restricted']}`", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="server-roles", description="Admin: set allowed role IDs (comma-separated, blank = all in public)")
    async def server_roles(interaction: discord.Interaction, role_ids: str = ""):
        if not await bot.guard(interaction, "server-roles"):
            return
        if not _is_guild_admin(interaction):
            await interaction.response.send_message("⛔ Administrator permission required.", ephemeral=True)
            return
        try:
            roles = [r.strip() for r in role_ids.split(",") if r.strip()]
            cfg = bot.api.update_guild_config(str(interaction.guild_id), {"allowed_role_ids": roles}, interaction.user.id, is_admin=True)
            await interaction.response.send_message(f"Allowed roles updated: `{cfg['allowed_role_ids']}`", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="server-commands", description="Admin: disable specific commands (comma-separated)")
    async def server_commands(interaction: discord.Interaction, disabled_commands: str = ""):
        if not await bot.guard(interaction, "server-commands"):
            return
        if not _is_guild_admin(interaction):
            await interaction.response.send_message("⛔ Administrator permission required.", ephemeral=True)
            return
        try:
            cmds = [c.strip().lower() for c in disabled_commands.split(",") if c.strip()]
            cfg = bot.api.update_guild_config(str(interaction.guild_id), {"disabled_commands": cmds}, interaction.user.id, is_admin=True)
            await interaction.response.send_message(f"Disabled commands updated: `{cfg['disabled_commands']}`", ephemeral=True)
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    @bot.tree.command(name="server-info", description="View PokémonPilot server configuration & usage count")
    async def server_info(interaction: discord.Interaction):
        if not await bot.guard(interaction, "server-info"):
            return
        if not interaction.guild_id:
            await interaction.response.send_message("Use this command inside a Discord server.", ephemeral=True)
            return
        try:
            cfg = bot.api.get_guild_config(str(interaction.guild_id), str(interaction.user.id))
            await interaction.response.send_message(
                f"**{interaction.guild.name}** · Mode: `{cfg['mode']}` · Default format: `{cfg['default_format']}` · Usage: **{cfg['usage_count']}** · Disabled: `{cfg['disabled_commands']}`",
                ephemeral=True,
            )
        except PilotAPIError as e:
            await interaction.response.send_message(f"Error: {e}", ephemeral=True)

    return bot


def main():
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        print("ERROR: DISCORD_BOT_TOKEN is not set. Set it in your environment or Render Worker settings.", file=sys.stderr)
        sys.exit(1)
    bot = build_bot()
    bot.run(token)


if __name__ == "__main__":
    main()
