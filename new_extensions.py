"""
new_extensions.py
=================
Implementa:
  1. Sistema de Loja aprimorado  (/loja_config2)
     - Painel de config com "Adicionar Produto" (modal), "Enviar Painel"
     - Fluxo de compra automático (verifica coins, entrega por DM ou Ticket)
     - Configuração de entrega: DM ou Ticket

  2. Sistema de Streamer  (/streamer_config)
     - Painel administrativo para gerenciar streamers/filas de aposta
     - Canal privado por streamer com painel e fila em tempo real
     - Botões "Começar Aposta" e "Fechar Aposta"
     - Integra com o fluxo de apostas existente

  3. /canais_ticket
     - Configura canais/categoria do sistema de tickets
     - Tickets como canais normais (não threads)
     - Limite de 1 ticket aberto por usuário
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from typing import Any, Optional

import discord


# ── Emojis novos ──────────────────────────────────────────────────────────────
EM = {
    "sucesso":   "<a:sucesso_animado:1516913609303658506>",
    "erro":      "<a:erro_animado:1516913586054631558>",
    "aviso":     "<a:alerta_staff_animado:1516913572280533063>",
    "config":    "<:config:1516913563531215009>",
    "adicionar": "<:adicionar:1516913558238265563>",
    "remover":   "<:remover:1516913556812075028>",
    "editar":    "<:editar:1516913582070304768>",
    "loja":      "<:loja_carrinho:1516913591817736212>",
    "coins":     "<:coins:1516913545856417972>",
    "preco":     "<:preco:1516913562147229726>",
    "presente":  "<:presente:1516913602399834132>",
    "ranking":   "<a:ranking:1516913552034631721>",
    "staff":     "<:staff:1516913606795464805>",
    "ticket":    "<:divulgacao:1516913611304603842>",
    "suporte":   "<:56644tools1:1516917629841969232>",
    "pix":       "<:pix:1516913599988105378>",
    "freefire":  "<:free_fire:1516913587967361055>",
    "modo":      "<:modoapostas:1516913590530080998>",
    "sala":      "<:salas:1516920962258305075>",
    "online":    "<:online:1516915759790559315>",
    "offline":   "<:offline:1516915772922794015>",
    "relogio":   "<:relogio:1516913566253580470>",
    "cadeado":   "<:cadeado_privado:1516913578077061130>",
    "perfil":    "<:perfil_usuario:1516913596842643557>",
    "iniciar":   "<:iniciar:1516913565028716625>",
    "parar":     "<:parar:1516913548146769940>",
    "sair":      "<:sair:1516917997539692655>",
    "sino":      "<a:anuncio_animado:1516913573748539402>",
    "divulgacao":"<:divulgacao:1516913611304603842>",
    "ranking_trofeu": "<:ranking_trofeu:1516913603863908373>",
    "dinheiro":  "<a:dinheiro_animado:1516913580614619157>",
}

STREAMER_MODES = [
    discord.SelectOption(label="1v1 Emulador", value="1v1 Emulador", emoji="<:emulador_bluestacks:1516913584679026731>"),
    discord.SelectOption(label="1v1 Mobile",   value="1v1 Mobile",   emoji="<:free_fire:1516913587967361055>"),
    discord.SelectOption(label="2v2 Emulador", value="2v2 Emulador", emoji="<:emulador_bluestacks:1516913584679026731>"),
    discord.SelectOption(label="2v2 Mobile",   value="2v2 Mobile",   emoji="<:free_fire:1516913587967361055>"),
    discord.SelectOption(label="3v3 Emulador", value="3v3 Emulador", emoji="<:emulador_bluestacks:1516913584679026731>"),
    discord.SelectOption(label="3v3 Mobile",   value="3v3 Mobile",   emoji="<:free_fire:1516913587967361055>"),
    discord.SelectOption(label="4v4 Emulador", value="4v4 Emulador", emoji="<:emulador_bluestacks:1516913584679026731>"),
    discord.SelectOption(label="4v4 Mobile",   value="4v4 Mobile",   emoji="<:free_fire:1516913587967361055>"),
    discord.SelectOption(label="Misto",        value="Misto",        emoji="<:modoapostas:1516913590530080998>"),
]


def setup(ctx: dict[str, Any]) -> None:
    bot            = ctx["bot"]
    store          = ctx["store"]
    red_embed      = ctx["red_embed"]
    owner_only     = ctx["owner_only"]
    deny_owner     = ctx["deny_owner"]
    cents_to_money = ctx["cents_to_money"]
    money_to_cents = ctx["money_to_cents"]
    ensure_channel_name = ctx["ensure_channel_name"]

    # ── helpers de coins ──────────────────────────────────────────────────────

    def get_coins(guild_id: int, user_id: int) -> int:
        store.conn.execute(
            "INSERT OR IGNORE INTO user_coins (guild_id, user_id, coins) VALUES (?,?,0)",
            (guild_id, user_id),
        )
        store.conn.commit()
        row = store.conn.execute(
            "SELECT coins FROM user_coins WHERE guild_id=? AND user_id=?",
            (guild_id, user_id),
        ).fetchone()
        return int(row["coins"]) if row else 0

    def spend_coins(guild_id: int, user_id: int, amount: int) -> None:
        store.conn.execute(
            "UPDATE user_coins SET coins=coins-? WHERE guild_id=? AND user_id=?",
            (amount, guild_id, user_id),
        )
        store.conn.execute(
            "INSERT INTO coin_logs (guild_id,user_id,amount,reason) VALUES (?,?,?,?)",
            (guild_id, user_id, -amount, "compra na loja"),
        )
        store.conn.commit()

    # ──────────────────────────────────────────────────────────────────────────
    # SCHEMA
    # ──────────────────────────────────────────────────────────────────────────
    store.conn.executescript("""
        CREATE TABLE IF NOT EXISTS store_config (
            guild_id     INTEGER PRIMARY KEY,
            delivery     TEXT    NOT NULL DEFAULT 'dm',
            ticket_category_id INTEGER
        );
        CREATE TABLE IF NOT EXISTS streamer_config (
            guild_id         INTEGER PRIMARY KEY,
            streamer_role_id INTEGER,
            bet_category_id  INTEGER
        );
        CREATE TABLE IF NOT EXISTS streamers (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            guild_id     INTEGER NOT NULL,
            user_id      INTEGER NOT NULL,
            name         TEXT    NOT NULL,
            rules        TEXT,
            queue_value  INTEGER NOT NULL DEFAULT 0,
            mode         TEXT    NOT NULL DEFAULT '1v1 Mobile',
            channel_id   INTEGER,
            bet_channel_id INTEGER,
            active       INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS streamer_queue (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            streamer_id  INTEGER NOT NULL,
            user_id      INTEGER NOT NULL,
            joined_at    TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)
    # Adicionar coluna delivery_mode a store_products se não existir
    store.ensure_columns("store_products", {"delivery_mode": "TEXT NOT NULL DEFAULT 'dm'"})
    store.conn.commit()

    # ──────────────────────────────────────────────────────────────────────────
    # 1. SISTEMA DE LOJA APRIMORADO
    # ──────────────────────────────────────────────────────────────────────────

    def get_store_config(guild_id: int) -> sqlite3.Row:
        store.conn.execute("INSERT OR IGNORE INTO store_config (guild_id) VALUES (?)", (guild_id,))
        store.conn.commit()
        return store.conn.execute("SELECT * FROM store_config WHERE guild_id=?", (guild_id,)).fetchone()

    def products_list(guild_id: int) -> list[sqlite3.Row]:
        return store.conn.execute(
            "SELECT * FROM store_products WHERE guild_id=? AND active=1 ORDER BY id",
            (guild_id,),
        ).fetchall()

    def store2_embed(guild_id: int) -> discord.Embed:
        cfg = get_store_config(guild_id)
        rows = products_list(guild_id)
        delivery_label = "DM" if cfg["delivery"] == "dm" else "Ticket"
        if rows:
            items = "\n".join(
                f"{EM['preco']} **#{r['id']}** {r['name']} — **{r['price']} coins**\n"
                f"  ↳ {r['description'] or 'Sem descrição'}"
                for r in rows
            )
        else:
            items = "Nenhum produto cadastrado ainda."
        return discord.Embed(
            title=f"╭ {EM['loja']}・𝐋𝐎𝐉𝐀 𝐂𝐎𝐈𝐍 ╮",
            description=(
                f"{EM['config']} **Entrega:** {delivery_label}\n\n"
                f"{EM['presente']} **Produtos Disponíveis**\n{items}"
            ),
            color=discord.Color(0x2B2D31),
        )

    # ── Modal: adicionar produto ──────────────────────────────────────────────

    class AddProductModal2(discord.ui.Modal, title="Adicionar Produto"):
        nome       = discord.ui.TextInput(label="Nome do produto", max_length=80)
        preco      = discord.ui.TextInput(label="Preço em coins", placeholder="Ex: 50", max_length=8)
        descricao  = discord.ui.TextInput(
            label="Descrição",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=300,
        )
        cargo      = discord.ui.TextInput(label="ID do cargo a entregar (opcional)", required=False, max_length=30)
        conteudo   = discord.ui.TextInput(
            label="Conteúdo entregue via DM (opcional)",
            required=False,
            style=discord.TextStyle.paragraph,
            max_length=800,
        )

        async def on_submit(self, interaction: discord.Interaction):
            try:
                preco_val = int(str(self.preco).strip())
            except ValueError:
                await interaction.response.send_message(f"{EM['erro']} Preço inválido.", ephemeral=True)
                return
            role_id = int(str(self.cargo)) if str(self.cargo).strip().isdigit() else None
            desc = str(self.descricao).strip() or None
            conteudo_val = str(self.conteudo).strip() or None
            # Salvamos conteudo_val na coluna description como prefixo especial se necessário
            # Para não quebrar schema, guardamos em description com separador |CONTENT|
            desc_stored = desc or ""
            if conteudo_val:
                desc_stored = (desc_stored + f"|CONTENT|{conteudo_val}")
            store.conn.execute(
                "INSERT INTO store_products (guild_id, name, price, description, role_id) VALUES (?,?,?,?,?)",
                (interaction.guild_id, str(self.nome), preco_val, desc_stored, role_id),
            )
            store.conn.commit()
            await interaction.response.send_message(
                embed=red_embed(
                    f"╭ {EM['sucesso']}・𝐏𝐑𝐎𝐃𝐔𝐓𝐎 𝐀𝐃𝐈𝐂𝐈𝐎𝐍𝐀𝐃𝐎 ╮",
                    f"{EM['sucesso']} **{self.nome}** adicionado com sucesso!\n"
                    f"{EM['preco']} Preço: **{preco_val} coins**",
                ),
                ephemeral=True,
            )

    # ── Select: escolher produto para comprar ─────────────────────────────────

    class BuyProductSelect(discord.ui.Select):
        def __init__(self, guild_id: int, products: list[sqlite3.Row]):
            self.products_map = {str(p["id"]): p for p in products}
            options = [
                discord.SelectOption(
                    label=f"{p['name']} — {p['price']} coins",
                    description=(p["description"] or "")[:50].split("|CONTENT|")[0] or "Sem descrição",
                    value=str(p["id"]),
                    emoji=EM["preco"],
                )
                for p in products[:25]
            ]
            super().__init__(placeholder="Selecione um produto para comprar…", options=options)
            self.guild_id = guild_id

        async def callback(self, interaction: discord.Interaction):
            product = self.products_map.get(self.values[0])
            if not product:
                await interaction.response.send_message(f"{EM['erro']} Produto não encontrado.", ephemeral=True)
                return
            await interaction.response.send_message(
                embed=red_embed(
                    f"╭ {EM['loja']}・𝐂𝐎𝐌𝐏𝐑𝐀𝐑 ╮",
                    f"{EM['preco']} **Produto:** {product['name']}\n"
                    f"{EM['coins']} **Preço:** {product['price']} coins\n"
                    f"{EM['presente']} {(product['description'] or '').split('|CONTENT|')[0] or 'Sem descrição'}\n\n"
                    f"{EM['aviso']} Confirme a compra clicando em **Comprar**.",
                ),
                view=BuyConfirmView(self.guild_id, product),
                ephemeral=True,
            )

    class BuySelectView(discord.ui.View):
        def __init__(self, guild_id: int, products: list[sqlite3.Row]):
            super().__init__(timeout=60)
            self.add_item(BuyProductSelect(guild_id, products))

    # ── View: confirmar compra ────────────────────────────────────────────────

    class BuyConfirmView(discord.ui.View):
        def __init__(self, guild_id: int, product: sqlite3.Row):
            super().__init__(timeout=60)
            self.guild_id = guild_id
            self.product  = product

        @discord.ui.button(label="Comprar", style=discord.ButtonStyle.success)
        async def comprar(self, interaction: discord.Interaction, button: discord.ui.Button):
            p = self.product
            saldo = get_coins(self.guild_id, interaction.user.id)
            if saldo < p["price"]:
                await interaction.response.send_message(
                    f"{EM['erro']} Saldo insuficiente. Você tem **{saldo}** coins e precisa de **{p['price']}**.",
                    ephemeral=True,
                )
                return

            spend_coins(self.guild_id, interaction.user.id, p["price"])

            cfg = get_store_config(self.guild_id)
            delivery = cfg["delivery"]

            # Separar descrição e conteúdo
            raw_desc = p["description"] or ""
            if "|CONTENT|" in raw_desc:
                desc_part, content_part = raw_desc.split("|CONTENT|", 1)
            else:
                desc_part, content_part = raw_desc, ""

            # Entregar cargo se configurado
            role_given = False
            if p["role_id"] and isinstance(interaction.user, discord.Member):
                role = interaction.guild.get_role(p["role_id"])
                if role:
                    try:
                        await interaction.user.add_roles(role, reason=f"Compra na loja: {p['name']}")
                        role_given = True
                    except discord.HTTPException:
                        pass

            if delivery == "dm":
                # Entrega por DM
                dm_msg = (
                    f"╭ {EM['sucesso']}・𝐂𝐎𝐌𝐏𝐑𝐀 𝐂𝐎𝐍𝐅𝐈𝐑𝐌𝐀𝐃𝐀 ╮\n\n"
                    f"{EM['loja']} **Produto:** {p['name']}\n"
                    f"{EM['coins']} **Pago:** {p['price']} coins\n"
                )
                if role_given:
                    dm_msg += f"{EM['sucesso']} Cargo entregue com sucesso!\n"
                if content_part:
                    dm_msg += f"\n{EM['presente']} **Conteúdo do produto:**\n{content_part}"
                try:
                    await interaction.user.send(dm_msg)
                    await interaction.response.send_message(
                        f"{EM['sucesso']} Compra realizada! Verifique sua DM.",
                        ephemeral=True,
                    )
                except discord.Forbidden:
                    await interaction.response.send_message(
                        f"{EM['aviso']} Compra realizada! Mas não consegui te enviar DM (verifique suas configurações de privacidade).",
                        ephemeral=True,
                    )
            else:
                # Entrega por Ticket — abre ticket automático
                ts = store.ticket_settings(self.guild_id)
                if not ts or not ts["category_id"]:
                    await interaction.response.send_message(
                        f"{EM['aviso']} Compra realizada! Mas o sistema de ticket não está configurado. Fale com um administrador.",
                        ephemeral=True,
                    )
                    return
                category = interaction.guild.get_channel(ts["category_id"])
                staff_role = interaction.guild.get_role(ts["staff_role_id"]) if ts["staff_role_id"] else None
                overwrites = {
                    interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                    interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
                    interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
                }
                if staff_role:
                    overwrites[staff_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
                channel_name = ensure_channel_name(f"compra-{interaction.user.display_name}-{p['name']}")
                try:
                    channel = await interaction.guild.create_text_channel(channel_name, category=category, overwrites=overwrites)
                    ticket_id = store.create_ticket(self.guild_id, channel.id, interaction.user.id, f"Compra: {p['name']}")
                    embed_ticket = red_embed(
                        f"╭ {EM['loja']}・𝐄𝐍𝐓𝐑𝐄𝐆𝐀 𝐃𝐄 𝐏𝐑𝐎𝐃𝐔𝐓𝐎 ╮",
                        f"{EM['perfil']} **Comprador:** {interaction.user.mention}\n"
                        f"{EM['loja']} **Produto:** {p['name']}\n"
                        f"{EM['coins']} **Coins pagos:** {p['price']}\n"
                        + (f"{EM['presente']} **Conteúdo:** {content_part}\n" if content_part else "")
                        + (f"\n{EM['aviso']} Um membro da equipe irá realizar a entrega em breve." if not content_part else ""),
                    )
                    await channel.send(
                        content=f"{interaction.user.mention}{' ' + staff_role.mention if staff_role else ''}",
                        embed=embed_ticket,
                        view=TicketCloseView(ticket_id),
                    )
                    await interaction.response.send_message(
                        f"{EM['sucesso']} Compra realizada! Ticket de entrega criado: {channel.mention}",
                        ephemeral=True,
                    )
                except discord.HTTPException as exc:
                    await interaction.response.send_message(f"{EM['erro']} Erro ao criar ticket: {exc}", ephemeral=True)

        @discord.ui.button(label="Cancelar", style=discord.ButtonStyle.secondary)
        async def cancelar(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(f"{EM['sair']} Compra cancelada.", ephemeral=True)

    class TicketCloseView(discord.ui.View):
        def __init__(self, ticket_id: int):
            super().__init__(timeout=None)
            self.ticket_id = ticket_id

        @discord.ui.button(label="Fechar Ticket", emoji=EM["sair"], style=discord.ButtonStyle.danger, custom_id="store_ticket_close")
        async def fechar(self, interaction: discord.Interaction, button: discord.ui.Button):
            store.close_ticket(interaction.channel.id)
            await interaction.response.send_message(f"{EM['sucesso']} Ticket fechado!", ephemeral=True)
            await asyncio.sleep(3)
            try:
                await interaction.channel.delete()
            except discord.HTTPException:
                pass

    # ── Painel público da loja ────────────────────────────────────────────────

    class StorePublicView2(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=None)

        @discord.ui.button(label="Selecionar Produto", emoji=EM["loja"], style=discord.ButtonStyle.success, custom_id="store2_select_product")
        async def selecionar(self, interaction: discord.Interaction, button: discord.ui.Button):
            products = products_list(interaction.guild_id)
            if not products:
                await interaction.response.send_message(f"{EM['erro']} Nenhum produto disponível.", ephemeral=True)
                return
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['loja']}・𝐒𝐄𝐋𝐄𝐂𝐈𝐎𝐍𝐀𝐑 𝐏𝐑𝐎𝐃𝐔𝐓𝐎 ╮", f"{EM['aviso']} Escolha um produto abaixo:"),
                view=BuySelectView(interaction.guild_id, products),
                ephemeral=True,
            )

        @discord.ui.button(label="Meu Saldo", emoji=EM["coins"], style=discord.ButtonStyle.secondary, custom_id="store2_balance")
        async def saldo(self, interaction: discord.Interaction, button: discord.ui.Button):
            coins = get_coins(interaction.guild_id, interaction.user.id)
            await interaction.response.send_message(
                f"{EM['coins']} Seu saldo atual: **{coins} coins**", ephemeral=True
            )

    # ── Select: tipo de entrega ───────────────────────────────────────────────

    class DeliveryTypeSelect(discord.ui.Select):
        def __init__(self, guild_id: int):
            self.guild_id = guild_id
            options = [
                discord.SelectOption(label="DM (envio direto na DM do comprador)", value="dm", emoji=EM["perfil"]),
                discord.SelectOption(label="Ticket (abre ticket de entrega)", value="ticket", emoji=EM["ticket"]),
            ]
            super().__init__(placeholder="Selecione o método de entrega…", options=options)

        async def callback(self, interaction: discord.Interaction):
            delivery = self.values[0]
            store.conn.execute(
                "INSERT OR REPLACE INTO store_config (guild_id, delivery) VALUES (?,?)",
                (self.guild_id, delivery),
            )
            store.conn.commit()
            label = "DM" if delivery == "dm" else "Ticket"
            await interaction.response.send_message(
                f"{EM['sucesso']} Método de entrega definido como **{label}**.", ephemeral=True
            )

    class DeliverySelectView(discord.ui.View):
        def __init__(self, guild_id: int):
            super().__init__(timeout=60)
            self.add_item(DeliveryTypeSelect(guild_id))

    # ── Painel de configuração da loja ────────────────────────────────────────

    class StoreConfigView2(discord.ui.View):
        def __init__(self, guild_id: int):
            super().__init__(timeout=300)
            self.guild_id = guild_id

        @discord.ui.button(label="Adicionar Produto", emoji=EM["adicionar"], style=discord.ButtonStyle.success, row=0)
        async def add_product(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_modal(AddProductModal2())

        @discord.ui.button(label="Remover Produto", emoji=EM["remover"], style=discord.ButtonStyle.danger, row=0)
        async def remove_product(self, interaction: discord.Interaction, button: discord.ui.Button):
            products = products_list(self.guild_id)
            if not products:
                await interaction.response.send_message(f"{EM['erro']} Nenhum produto cadastrado.", ephemeral=True)
                return
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['remover']}・𝐑𝐄𝐌𝐎𝐕𝐄𝐑 𝐏𝐑𝐎𝐃𝐔𝐓𝐎 ╮", f"{EM['aviso']} Selecione o produto a remover:"),
                view=RemoveProductSelectView(self.guild_id, products),
                ephemeral=True,
            )

        @discord.ui.button(label="Entrega (DM/Ticket)", emoji=EM["config"], style=discord.ButtonStyle.secondary, row=0)
        async def delivery(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['config']}・𝐄𝐍𝐓𝐑𝐄𝐆𝐀 ╮", "Selecione como os produtos serão entregues:"),
                view=DeliverySelectView(self.guild_id),
                ephemeral=True,
            )

        @discord.ui.button(label="Enviar Painel", emoji=EM["sucesso"], style=discord.ButtonStyle.primary, row=1)
        async def send_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.channel.send(embed=store2_embed(self.guild_id), view=StorePublicView2())
            await interaction.response.send_message(f"{EM['sucesso']} Painel da loja enviado!", ephemeral=True)

        @discord.ui.button(label="Ver Loja", emoji=EM["loja"], style=discord.ButtonStyle.secondary, row=1)
        async def ver_loja(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(embed=store2_embed(self.guild_id), ephemeral=True)

    class RemoveProductSelectView(discord.ui.View):
        def __init__(self, guild_id: int, products: list[sqlite3.Row]):
            super().__init__(timeout=60)
            self.guild_id = guild_id

            class _Select(discord.ui.Select):
                def __init__(self_inner):
                    options = [
                        discord.SelectOption(label=f"#{p['id']} {p['name']}", value=str(p["id"]))
                        for p in products[:25]
                    ]
                    super().__init__(placeholder="Selecionar produto…", options=options)

                async def callback(self_inner, interaction: discord.Interaction):
                    pid = int(self_inner.values[0])
                    store.conn.execute(
                        "UPDATE store_products SET active=0 WHERE guild_id=? AND id=?",
                        (guild_id, pid),
                    )
                    store.conn.commit()
                    await interaction.response.send_message(f"{EM['sucesso']} Produto **#{pid}** removido.", ephemeral=True)

            self.add_item(_Select())

    @bot.tree.command(name="loja_config2", description="Painel completo de configuração da loja com entrega automática")
    async def loja_config2(interaction: discord.Interaction):
        if not owner_only(interaction.user):
            await deny_owner(interaction)
            return
        await interaction.response.send_message(
            embed=store2_embed(interaction.guild_id),
            view=StoreConfigView2(interaction.guild_id),
            ephemeral=True,
        )

    async def _new_register_persistent_views():
        bot.add_view(StorePublicView2())

    bot.add_listener(_new_register_persistent_views, "on_ready")

    # ──────────────────────────────────────────────────────────────────────────
    # 2. SISTEMA DE STREAMER
    # ──────────────────────────────────────────────────────────────────────────

    def get_streamer_cfg(guild_id: int) -> sqlite3.Row:
        store.conn.execute("INSERT OR IGNORE INTO streamer_config (guild_id) VALUES (?)", (guild_id,))
        store.conn.commit()
        return store.conn.execute("SELECT * FROM streamer_config WHERE guild_id=?", (guild_id,)).fetchone()

    def has_streamer_role(member: discord.Member, guild_id: int) -> bool:
        cfg = get_streamer_cfg(guild_id)
        if not cfg["streamer_role_id"]:
            return False
        return any(r.id == cfg["streamer_role_id"] for r in member.roles)

    def get_streamer(streamer_id: int) -> Optional[sqlite3.Row]:
        return store.conn.execute("SELECT * FROM streamers WHERE id=?", (streamer_id,)).fetchone()

    def get_streamer_queue(streamer_id: int) -> list[sqlite3.Row]:
        return store.conn.execute(
            "SELECT * FROM streamer_queue WHERE streamer_id=? ORDER BY id",
            (streamer_id,),
        ).fetchall()

    def streamer_panel_embed(streamer: sqlite3.Row, guild: discord.Guild) -> discord.Embed:
        queue = get_streamer_queue(streamer["id"])
        queue_text = "\n".join(
            f"**{i}.** <@{q['user_id']}>"
            for i, q in enumerate(queue, 1)
        ) or f"{EM['aviso']} Fila vazia"
        return discord.Embed(
            title=f"╭ {EM['modo']}・𝐒𝐓𝐑𝐄𝐀𝐌𝐄𝐑 - {streamer['name'].upper()} ╮",
            description=(
                f"{EM['freefire']} **Modo:** {streamer['mode']}\n"
                f"{EM['preco']} **Valor da fila:** {cents_to_money(streamer['queue_value'])}\n"
                f"{EM['aviso']} **Regras:** {streamer['rules'] or 'Não definidas'}\n\n"
                f"{EM['perfil']} **Fila ({len(queue)} na fila):**\n{queue_text}"
            ),
            color=discord.Color(0x2B2D31),
        )

    def public_streamer_embed(streamer: sqlite3.Row) -> discord.Embed:
        queue = get_streamer_queue(streamer["id"])
        queue_text = "\n".join(
            f"**{i}.** <@{q['user_id']}>"
            for i, q in enumerate(queue, 1)
        ) or f"{EM['aviso']} Fila vazia"
        return discord.Embed(
            title=f"╭ {EM['modo']}・𝐀𝐏𝐎𝐒𝐓𝐀𝐒 - {streamer['name'].upper()} ╮",
            description=(
                f"{EM['freefire']} **Modo:** {streamer['mode']}\n"
                f"{EM['preco']} **Valor:** {cents_to_money(streamer['queue_value'])}\n"
                f"{EM['aviso']} **Regras:** {streamer['rules'] or 'Não definidas'}\n\n"
                f"{EM['perfil']} **Fila ({len(queue)} aguardando):**\n{queue_text}"
            ),
            color=discord.Color(0x2B2D31),
        )

    async def refresh_streamer_panel(guild: discord.Guild, streamer_id: int) -> None:
        """Atualiza o painel privado do streamer em tempo real."""
        streamer = get_streamer(streamer_id)
        if not streamer or not streamer["channel_id"]:
            return
        channel = guild.get_channel(streamer["channel_id"])
        if not channel:
            return
        # Procurar painel existente (última mensagem do bot)
        try:
            async for msg in channel.history(limit=20):
                if msg.author == guild.me and msg.embeds:
                    await msg.edit(embed=streamer_panel_embed(streamer, guild))
                    return
        except discord.HTTPException:
            pass

    async def refresh_public_bet_panel(guild: discord.Guild, streamer_id: int) -> None:
        """Atualiza o painel público do canal de aposta."""
        streamer = get_streamer(streamer_id)
        if not streamer or not streamer["bet_channel_id"]:
            return
        channel = guild.get_channel(streamer["bet_channel_id"])
        if not channel:
            return
        try:
            async for msg in channel.history(limit=20):
                if msg.author == guild.me and msg.embeds:
                    await msg.edit(embed=public_streamer_embed(streamer))
                    return
        except discord.HTTPException:
            pass

    # ── Painel público do canal de aposta ─────────────────────────────────────

    class PublicBetView(discord.ui.View):
        def __init__(self, streamer_id: int):
            super().__init__(timeout=None)
            self.streamer_id = streamer_id

        @discord.ui.button(label="Entrar na Fila", emoji=EM["adicionar"], style=discord.ButtonStyle.success, custom_id="streamer_join_queue")
        async def join_queue(self, interaction: discord.Interaction, button: discord.ui.Button):
            s_id = self.streamer_id
            # Verificar se já está na fila
            existing = store.conn.execute(
                "SELECT id FROM streamer_queue WHERE streamer_id=? AND user_id=?",
                (s_id, interaction.user.id),
            ).fetchone()
            if existing:
                await interaction.response.send_message(f"{EM['aviso']} Você já está na fila!", ephemeral=True)
                return
            store.conn.execute(
                "INSERT INTO streamer_queue (streamer_id, user_id) VALUES (?,?)",
                (s_id, interaction.user.id),
            )
            store.conn.commit()
            await interaction.response.send_message(f"{EM['sucesso']} Você entrou na fila!", ephemeral=True)
            asyncio.get_event_loop().create_task(refresh_public_bet_panel(interaction.guild, s_id))
            asyncio.get_event_loop().create_task(refresh_streamer_panel(interaction.guild, s_id))

        @discord.ui.button(label="Sair da Fila", emoji=EM["sair"], style=discord.ButtonStyle.danger, custom_id="streamer_leave_queue")
        async def leave_queue(self, interaction: discord.Interaction, button: discord.ui.Button):
            s_id = self.streamer_id
            store.conn.execute(
                "DELETE FROM streamer_queue WHERE streamer_id=? AND user_id=?",
                (s_id, interaction.user.id),
            )
            store.conn.commit()
            await interaction.response.send_message(f"{EM['sair']} Você saiu da fila.", ephemeral=True)
            asyncio.get_event_loop().create_task(refresh_public_bet_panel(interaction.guild, s_id))
            asyncio.get_event_loop().create_task(refresh_streamer_panel(interaction.guild, s_id))

    # ── Painel privado do streamer ─────────────────────────────────────────────

    class StreamerPrivateView(discord.ui.View):
        def __init__(self, streamer_id: int):
            super().__init__(timeout=None)
            self.streamer_id = streamer_id

        @discord.ui.button(label="Próxima Pessoa", emoji=EM["iniciar"], style=discord.ButtonStyle.success, row=0)
        async def proxima(self, interaction: discord.Interaction, button: discord.ui.Button):
            queue = get_streamer_queue(self.streamer_id)
            if not queue:
                await interaction.response.send_message(f"{EM['aviso']} A fila está vazia.", ephemeral=True)
                return
            next_user = queue[0]
            store.conn.execute("DELETE FROM streamer_queue WHERE id=?", (next_user["id"],))
            store.conn.commit()
            await interaction.response.send_message(
                f"{EM['iniciar']} Próximo da fila: <@{next_user['user_id']}>", ephemeral=False
            )
            asyncio.get_event_loop().create_task(refresh_streamer_panel(interaction.guild, self.streamer_id))
            asyncio.get_event_loop().create_task(refresh_public_bet_panel(interaction.guild, self.streamer_id))

        @discord.ui.button(label="Editar Configurações", emoji=EM["editar"], style=discord.ButtonStyle.secondary, row=0)
        async def editar(self, interaction: discord.Interaction, button: discord.ui.Button):
            streamer = get_streamer(self.streamer_id)
            if not streamer:
                await interaction.response.send_message(f"{EM['erro']} Streamer não encontrado.", ephemeral=True)
                return
            # Verificar permissão (dono ou o próprio streamer)
            is_owner = owner_only(interaction.user)
            is_self = streamer["user_id"] == interaction.user.id
            if not is_owner and not is_self:
                await interaction.response.send_message(f"{EM['erro']} Sem permissão.", ephemeral=True)
                return
            await interaction.response.send_modal(StreamerEditModal(self.streamer_id))

        @discord.ui.button(label="Começar Aposta", emoji=EM["modo"], style=discord.ButtonStyle.primary, row=1)
        async def comecar_aposta(self, interaction: discord.Interaction, button: discord.ui.Button):
            streamer = get_streamer(self.streamer_id)
            if not streamer:
                await interaction.response.send_message(f"{EM['erro']} Streamer não encontrado.", ephemeral=True)
                return
            is_owner = owner_only(interaction.user)
            is_self = streamer["user_id"] == interaction.user.id
            if not is_owner and not is_self:
                await interaction.response.send_message(f"{EM['erro']} Sem permissão.", ephemeral=True)
                return
            if streamer["bet_channel_id"]:
                ch = interaction.guild.get_channel(streamer["bet_channel_id"])
                if ch:
                    await interaction.response.send_message(
                        f"{EM['aviso']} Já existe um canal de aposta ativo: {ch.mention}", ephemeral=True
                    )
                    return
            # Criar canal de aposta na categoria configurada
            cfg = get_streamer_cfg(interaction.guild_id)
            bet_category = interaction.guild.get_channel(cfg["bet_category_id"]) if cfg["bet_category_id"] else None
            channel_name = ensure_channel_name(f"contra-{interaction.user.display_name}")
            overwrites = {
                interaction.guild.default_role: discord.PermissionOverwrite(view_channel=True, send_messages=False),
                interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
            }
            try:
                bet_channel = await interaction.guild.create_text_channel(
                    channel_name, category=bet_category, overwrites=overwrites
                )
                store.conn.execute(
                    "UPDATE streamers SET bet_channel_id=? WHERE id=?",
                    (bet_channel.id, self.streamer_id),
                )
                store.conn.commit()
                await bet_channel.send(embed=public_streamer_embed(streamer), view=PublicBetView(self.streamer_id))
                await interaction.response.send_message(
                    f"{EM['sucesso']} Canal de aposta criado: {bet_channel.mention}", ephemeral=True
                )
            except discord.HTTPException as exc:
                await interaction.response.send_message(f"{EM['erro']} Erro ao criar canal: {exc}", ephemeral=True)

        @discord.ui.button(label="Fechar Aposta", emoji=EM["parar"], style=discord.ButtonStyle.danger, row=1)
        async def fechar_aposta(self, interaction: discord.Interaction, button: discord.ui.Button):
            streamer = get_streamer(self.streamer_id)
            if not streamer:
                await interaction.response.send_message(f"{EM['erro']} Streamer não encontrado.", ephemeral=True)
                return
            is_owner = owner_only(interaction.user)
            is_self = streamer["user_id"] == interaction.user.id
            if not is_owner and not is_self:
                await interaction.response.send_message(f"{EM['erro']} Sem permissão.", ephemeral=True)
                return
            if not streamer["bet_channel_id"]:
                await interaction.response.send_message(f"{EM['aviso']} Nenhum canal de aposta ativo.", ephemeral=True)
                return
            ch = interaction.guild.get_channel(streamer["bet_channel_id"])
            store.conn.execute("UPDATE streamers SET bet_channel_id=NULL WHERE id=?", (self.streamer_id,))
            store.conn.commit()
            await interaction.response.send_message(f"{EM['sucesso']} Canal de aposta fechado.", ephemeral=True)
            if ch:
                try:
                    await ch.delete()
                except discord.HTTPException:
                    pass

    class StreamerEditModal(discord.ui.Modal, title="Editar Configurações"):
        regras    = discord.ui.TextInput(label="Regras", required=False, style=discord.TextStyle.paragraph, max_length=500)
        valor     = discord.ui.TextInput(label="Valor da fila (ex: 10,00)", required=False, max_length=20)

        def __init__(self, streamer_id: int):
            super().__init__()
            self.streamer_id = streamer_id

        async def on_submit(self, interaction: discord.Interaction):
            try:
                streamer = get_streamer(self.streamer_id)
                if not streamer:
                    await interaction.response.send_message(f"{EM['erro']} Não encontrado.", ephemeral=True)
                    return
                updates = []
                params = []
                if str(self.regras).strip():
                    updates.append("rules=?")
                    params.append(str(self.regras).strip())
                if str(self.valor).strip():
                    updates.append("queue_value=?")
                    params.append(money_to_cents(str(self.valor).strip()))
                if updates:
                    params.append(self.streamer_id)
                    store.conn.execute(
                        f"UPDATE streamers SET {', '.join(updates)} WHERE id=?",
                        params,
                    )
                    store.conn.commit()
                await interaction.response.send_message(f"{EM['sucesso']} Configurações atualizadas.", ephemeral=True)
                asyncio.get_event_loop().create_task(refresh_streamer_panel(interaction.guild, self.streamer_id))
            except Exception as exc:
                await interaction.response.send_message(f"{EM['erro']} Erro: {exc}", ephemeral=True)

    # ── Modal para selecionar modo do streamer ────────────────────────────────

    class StreamerModeSelect(discord.ui.Select):
        def __init__(self, name: str, rules: str, queue_value: str, mention_id: int):
            self.s_name = name
            self.s_rules = rules
            self.s_queue_value = queue_value
            self.s_mention_id = mention_id
            super().__init__(placeholder="Selecione o modo…", options=STREAMER_MODES)

        async def callback(self, interaction: discord.Interaction):
            mode = self.values[0]
            # Criar streamer no banco
            try:
                queue_val = money_to_cents(self.s_queue_value) if self.s_queue_value.strip() else 0
            except Exception:
                queue_val = 0
            # Verificar se o membro mencionado tem o cargo
            member = interaction.guild.get_member(self.s_mention_id)
            if not member:
                await interaction.response.send_message(f"{EM['erro']} Usuário não encontrado no servidor.", ephemeral=True)
                return
            cfg = get_streamer_cfg(interaction.guild_id)
            role_id = cfg["streamer_role_id"]
            if role_id and not any(r.id == role_id for r in member.roles):
                await interaction.response.send_message(
                    f"{EM['erro']} {member.mention} não possui o cargo de Streamer configurado.", ephemeral=True
                )
                return
            # Criar registro
            cur = store.conn.execute(
                "INSERT INTO streamers (guild_id, user_id, name, rules, queue_value, mode) VALUES (?,?,?,?,?,?)",
                (interaction.guild_id, member.id, self.s_name, self.s_rules or None, queue_val, mode),
            )
            store.conn.commit()
            streamer_id = cur.lastrowid
            # Criar canal privado
            owner_role_id = store.settings(interaction.guild_id)["owner_role_id"]
            owner_role = interaction.guild.get_role(owner_role_id) if owner_role_id else None
            overwrites = {
                interaction.guild.default_role: discord.PermissionOverwrite(view_channel=False),
                interaction.guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, manage_channels=True),
                member: discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True),
            }
            if owner_role:
                overwrites[owner_role] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            ch_name = ensure_channel_name(f"streamer-{self.s_name}")
            try:
                private_ch = await interaction.guild.create_text_channel(ch_name, overwrites=overwrites)
                store.conn.execute("UPDATE streamers SET channel_id=? WHERE id=?", (private_ch.id, streamer_id))
                store.conn.commit()
                streamer = get_streamer(streamer_id)
                await private_ch.send(embed=streamer_panel_embed(streamer, interaction.guild), view=StreamerPrivateView(streamer_id))
                await interaction.response.send_message(
                    f"{EM['sucesso']} Streamer **{self.s_name}** criado!\n"
                    f"{EM['cadeado']} Canal privado: {private_ch.mention}",
                    ephemeral=True,
                )
            except discord.HTTPException as exc:
                await interaction.response.send_message(f"{EM['erro']} Erro ao criar canal: {exc}", ephemeral=True)

    class StreamerModeSelectView(discord.ui.View):
        def __init__(self, name: str, rules: str, queue_value: str, mention_id: int):
            super().__init__(timeout=120)
            self.add_item(StreamerModeSelect(name, rules, queue_value, mention_id))

    class StreamerMentionModal(discord.ui.Modal, title="Mencionar Streamer Responsável"):
        mention = discord.ui.TextInput(
            label="ID do Discord do streamer responsável",
            placeholder="Ex: 123456789012345678",
            max_length=30,
        )

        def __init__(self, name: str, rules: str, queue_value: str):
            super().__init__()
            self.s_name = name
            self.s_rules = rules
            self.s_queue_value = queue_value

        async def on_submit(self, interaction: discord.Interaction):
            raw = str(self.mention).strip()
            if not raw.isdigit():
                await interaction.response.send_message(f"{EM['erro']} ID inválido.", ephemeral=True)
                return
            mention_id = int(raw)
            await interaction.response.send_message(
                embed=red_embed(
                    f"╭ {EM['modo']}・𝐒𝐄𝐋𝐄𝐂𝐈𝐎𝐍𝐀𝐑 𝐌𝐎𝐃𝐎 ╮",
                    f"{EM['aviso']} Selecione o modo de jogo para **{self.s_name}**:",
                ),
                view=StreamerModeSelectView(self.s_name, self.s_rules, self.s_queue_value, mention_id),
                ephemeral=True,
            )

    class AddStreamerModal(discord.ui.Modal, title="Adicionar Streamer"):
        nome        = discord.ui.TextInput(label="Nome do streamer", max_length=50)
        regras      = discord.ui.TextInput(label="Regras", required=False, style=discord.TextStyle.paragraph, max_length=500)
        valor_fila  = discord.ui.TextInput(label="Valor da fila (ex: 10,00)", required=False, max_length=20)

        async def on_submit(self, interaction: discord.Interaction):
            await interaction.response.send_modal(
                StreamerMentionModal(str(self.nome), str(self.regras), str(self.valor_fila))
            )

    # ── Selects para configurar cargo e categoria ─────────────────────────────

    class StreamerRoleSelect(discord.ui.RoleSelect):
        def __init__(self):
            super().__init__(placeholder="Selecionar cargo de Streamer", min_values=1, max_values=1)

        async def callback(self, interaction: discord.Interaction):
            role = self.values[0]
            store.conn.execute(
                "INSERT OR REPLACE INTO streamer_config (guild_id, streamer_role_id) VALUES (?,?)",
                (interaction.guild_id, role.id),
            )
            store.conn.commit()
            await interaction.response.send_message(
                f"{EM['sucesso']} Cargo de Streamer definido: {role.mention}", ephemeral=True
            )

    class StreamerCategorySelect(discord.ui.ChannelSelect):
        def __init__(self):
            super().__init__(
                placeholder="Selecionar categoria para canais de aposta",
                channel_types=[discord.ChannelType.category],
                min_values=1,
                max_values=1,
            )

        async def callback(self, interaction: discord.Interaction):
            cat = self.values[0]
            store.conn.execute(
                "INSERT OR REPLACE INTO streamer_config (guild_id, bet_category_id) VALUES (?,?)",
                (interaction.guild_id, cat.id),
            )
            store.conn.commit()
            await interaction.response.send_message(
                f"{EM['sucesso']} Categoria de apostas definida: **{cat.name}**", ephemeral=True
            )

    class StreamerRoleSelectView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=120)
            self.add_item(StreamerRoleSelect())

    class StreamerCategorySelectView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=120)
            self.add_item(StreamerCategorySelect())

    # ── Lista de streamers para remover ──────────────────────────────────────

    class RemoveStreamerSelect(discord.ui.Select):
        def __init__(self, guild_id: int, streamers_list: list[sqlite3.Row]):
            options = [
                discord.SelectOption(label=f"{s['name']} (<@{s['user_id']}>)", value=str(s["id"]))
                for s in streamers_list[:25]
            ]
            super().__init__(placeholder="Selecionar streamer para remover…", options=options)
            self.guild_id = guild_id

        async def callback(self, interaction: discord.Interaction):
            sid = int(self.values[0])
            streamer = get_streamer(sid)
            if streamer:
                # Deletar canal privado se existir
                if streamer["channel_id"]:
                    ch = interaction.guild.get_channel(streamer["channel_id"])
                    if ch:
                        try:
                            await ch.delete()
                        except discord.HTTPException:
                            pass
                # Deletar canal de aposta se existir
                if streamer["bet_channel_id"]:
                    ch = interaction.guild.get_channel(streamer["bet_channel_id"])
                    if ch:
                        try:
                            await ch.delete()
                        except discord.HTTPException:
                            pass
            store.conn.execute("UPDATE streamers SET active=0 WHERE id=?", (sid,))
            store.conn.execute("DELETE FROM streamer_queue WHERE streamer_id=?", (sid,))
            store.conn.commit()
            await interaction.response.send_message(f"{EM['sucesso']} Streamer removido.", ephemeral=True)

    class RemoveStreamerView(discord.ui.View):
        def __init__(self, guild_id: int, streamers_list: list[sqlite3.Row]):
            super().__init__(timeout=60)
            self.add_item(RemoveStreamerSelect(guild_id, streamers_list))

    # ── Painel principal do /streamer_config ──────────────────────────────────

    class StreamerConfigView(discord.ui.View):
        def __init__(self, guild_id: int):
            super().__init__(timeout=300)
            self.guild_id = guild_id

        @discord.ui.button(label="Cargo Streamer", emoji=EM["staff"], style=discord.ButtonStyle.secondary, row=0)
        async def set_role(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['staff']}・𝐂𝐀𝐑𝐆𝐎 𝐒𝐓𝐑𝐄𝐀𝐌𝐄𝐑 ╮", "Selecione o cargo que terá acesso ao painel de streamer:"),
                view=StreamerRoleSelectView(),
                ephemeral=True,
            )

        @discord.ui.button(label="Categoria Apostas", emoji=EM["sala"], style=discord.ButtonStyle.secondary, row=0)
        async def set_category(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['sala']}・𝐂𝐀𝐓𝐄𝐆𝐎𝐑𝐈𝐀 ╮", "Selecione a categoria onde os canais de aposta serão criados:"),
                view=StreamerCategorySelectView(),
                ephemeral=True,
            )

        @discord.ui.button(label="Adicionar Streamer", emoji=EM["adicionar"], style=discord.ButtonStyle.success, row=1)
        async def add_streamer(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_modal(AddStreamerModal())

        @discord.ui.button(label="Remover Streamer", emoji=EM["remover"], style=discord.ButtonStyle.danger, row=1)
        async def remove_streamer(self, interaction: discord.Interaction, button: discord.ui.Button):
            rows = store.conn.execute(
                "SELECT * FROM streamers WHERE guild_id=? AND active=1", (self.guild_id,)
            ).fetchall()
            if not rows:
                await interaction.response.send_message(f"{EM['aviso']} Nenhum streamer cadastrado.", ephemeral=True)
                return
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['remover']}・𝐑𝐄𝐌𝐎𝐕𝐄𝐑 𝐒𝐓𝐑𝐄𝐀𝐌𝐄𝐑 ╮", f"{EM['aviso']} Selecione o streamer:"),
                view=RemoveStreamerView(self.guild_id, rows),
                ephemeral=True,
            )

        @discord.ui.button(label="Ver Streamers", emoji=EM["ranking"], style=discord.ButtonStyle.secondary, row=2)
        async def list_streamers(self, interaction: discord.Interaction, button: discord.ui.Button):
            rows = store.conn.execute(
                "SELECT * FROM streamers WHERE guild_id=? AND active=1", (self.guild_id,)
            ).fetchall()
            if not rows:
                await interaction.response.send_message(f"{EM['aviso']} Nenhum streamer cadastrado.", ephemeral=True)
                return
            text = "\n".join(
                f"{EM['modo']} **{r['name']}** — <@{r['user_id']}> | {r['mode']} | {cents_to_money(r['queue_value'])}"
                for r in rows
            )
            await interaction.response.send_message(
                embed=red_embed(f"╭ {EM['ranking']}・𝐒𝐓𝐑𝐄𝐀𝐌𝐄𝐑𝐒 ╮", text),
                ephemeral=True,
            )

    def streamer_config_embed(guild_id: int) -> discord.Embed:
        cfg = get_streamer_cfg(guild_id)
        role_txt = f"<@&{cfg['streamer_role_id']}>" if cfg["streamer_role_id"] else "Não definido"
        cat_txt  = f"<#{cfg['bet_category_id']}>" if cfg["bet_category_id"] else "Não definido"
        count = store.conn.execute(
            "SELECT COUNT(*) AS n FROM streamers WHERE guild_id=? AND active=1", (guild_id,)
        ).fetchone()["n"]
        return discord.Embed(
            title=f"╭ {EM['modo']}・𝐒𝐓𝐑𝐄𝐀𝐌𝐄𝐑 𝐂𝐎𝐍𝐅𝐈𝐆 ╮",
            description=(
                f"{EM['staff']} **Cargo Streamer:** {role_txt}\n"
                f"{EM['sala']} **Categoria de apostas:** {cat_txt}\n"
                f"{EM['ranking']} **Streamers ativos:** {count}\n\n"
                f"{EM['aviso']} Streamers com o cargo configurado podem gerenciar sua própria fila."
            ),
            color=discord.Color(0x2B2D31),
        )

    try:
        bot.tree.remove_command("streamer_config")
    except Exception:
        pass

    @bot.tree.command(name="streamer_config", description="Painel de configuração do sistema de Streamer")
    async def streamer_config(interaction: discord.Interaction):
        if not owner_only(interaction.user):
            await deny_owner(interaction)
            return
        await interaction.response.send_message(
            embed=streamer_config_embed(interaction.guild_id),
            view=StreamerConfigView(interaction.guild_id),
            ephemeral=True,
        )

    # ──────────────────────────────────────────────────────────────────────────
    # 3. /canais_ticket — Configurar o sistema de tickets
    # ──────────────────────────────────────────────────────────────────────────

    class TicketCategorySelect(discord.ui.ChannelSelect):
        def __init__(self):
            super().__init__(
                placeholder="Selecionar categoria dos tickets",
                channel_types=[discord.ChannelType.category],
                min_values=1,
                max_values=1,
            )

        async def callback(self, interaction: discord.Interaction):
            cat = self.values[0]
            store.conn.execute("INSERT OR IGNORE INTO ticket_settings (guild_id) VALUES (?)", (interaction.guild_id,))
            store.conn.execute(
                "UPDATE ticket_settings SET category_id=? WHERE guild_id=?",
                (cat.id, interaction.guild_id),
            )
            store.conn.commit()
            await interaction.response.send_message(
                f"{EM['sucesso']} Categoria dos tickets: **{cat.name}**", ephemeral=True
            )

    class TicketStaffRoleSelect(discord.ui.RoleSelect):
        def __init__(self):
            super().__init__(placeholder="Selecionar cargo de suporte/staff", min_values=1, max_values=1)

        async def callback(self, interaction: discord.Interaction):
            role = self.values[0]
            store.conn.execute("INSERT OR IGNORE INTO ticket_settings (guild_id) VALUES (?)", (interaction.guild_id,))
            store.conn.execute(
                "UPDATE ticket_settings SET staff_role_id=? WHERE guild_id=?",
                (role.id, interaction.guild_id),
            )
            store.conn.commit()
            await interaction.response.send_message(
                f"{EM['sucesso']} Cargo de suporte: {role.mention}", ephemeral=True
            )

    class TicketCategorySelectView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=120)
            self.add_item(TicketCategorySelect())

    class TicketStaffRoleSelectView(discord.ui.View):
        def __init__(self):
            super().__init__(timeout=120)
            self.add_item(TicketStaffRoleSelect())

    class TicketConfigView(discord.ui.View):
        def __init__(self, guild_id: int):
            super().__init__(timeout=300)
            self.guild_id = guild_id

        @discord.ui.button(label="Categoria dos Tickets", emoji=EM["sala"], style=discord.ButtonStyle.secondary, row=0)
        async def set_category(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(
                embed=red_embed(
                    f"╭ {EM['sala']}・𝐂𝐀𝐓𝐄𝐆𝐎𝐑𝐈𝐀 ╮",
                    f"{EM['aviso']} Selecione a categoria onde os tickets serão abertos como canais:",
                ),
                view=TicketCategorySelectView(),
                ephemeral=True,
            )

        @discord.ui.button(label="Cargo de Suporte", emoji=EM["staff"], style=discord.ButtonStyle.secondary, row=0)
        async def set_staff(self, interaction: discord.Interaction, button: discord.ui.Button):
            await interaction.response.send_message(
                embed=red_embed(
                    f"╭ {EM['staff']}・𝐂𝐀𝐑𝐆𝐎 𝐒𝐔𝐏𝐎𝐑𝐓𝐄 ╮",
                    f"{EM['aviso']} Selecione o cargo que pode ver e responder os tickets:",
                ),
                view=TicketStaffRoleSelectView(),
                ephemeral=True,
            )

        @discord.ui.button(label="Enviar Painel de Ticket", emoji=EM["ticket"], style=discord.ButtonStyle.primary, row=1)
        async def send_ticket_panel(self, interaction: discord.Interaction, button: discord.ui.Button):
            # Reutilizar o painel de ticket existente do ctx se disponível
            if "TicketTopicSelect" in ctx:
                class _PanelView(discord.ui.View):
                    def __init__(self_inner):
                        super().__init__(timeout=None)
                        self_inner.add_item(ctx["TicketTopicSelect"]())
                await interaction.channel.send(
                    embed=red_embed(
                        f"╭ {EM['ticket']}・𝐒𝐔𝐏𝐎𝐑𝐓𝐄 ╮",
                        f"{EM['suporte']} Selecione uma categoria abaixo para abrir seu atendimento.\n"
                        f"{EM['aviso']} Você pode ter **apenas 1 ticket aberto** por vez.",
                    ),
                    view=_PanelView(),
                )
                await interaction.response.send_message(f"{EM['sucesso']} Painel de ticket enviado!", ephemeral=True)
            else:
                await interaction.response.send_message(f"{EM['erro']} Sistema de ticket não disponível.", ephemeral=True)

        @discord.ui.button(label="Ver Configuração", emoji=EM["config"], style=discord.ButtonStyle.secondary, row=1)
        async def ver_config(self, interaction: discord.Interaction, button: discord.ui.Button):
            ts = store.ticket_settings(self.guild_id)
            cat  = f"<#{ts['category_id']}>" if ts["category_id"] else "Não configurado"
            role = f"<@&{ts['staff_role_id']}>" if ts["staff_role_id"] else "Não configurado"
            abertos = store.conn.execute(
                "SELECT COUNT(*) AS n FROM support_tickets WHERE guild_id=? AND status='open'",
                (self.guild_id,),
            ).fetchone()["n"]
            await interaction.response.send_message(
                embed=red_embed(
                    f"╭ {EM['ticket']}・𝐂𝐎𝐍𝐅𝐈𝐆 𝐓𝐈𝐂𝐊𝐄𝐓 ╮",
                    f"{EM['sala']} **Categoria:** {cat}\n"
                    f"{EM['staff']} **Cargo suporte:** {role}\n"
                    f"{EM['aviso']} **Tickets abertos:** {abertos}",
                ),
                ephemeral=True,
            )

    try:
        bot.tree.remove_command("canais_ticket")
    except Exception:
        pass

    @bot.tree.command(name="canais_ticket", description="Configurar o sistema de tickets (canais, cargo, painel)")
    async def canais_ticket(interaction: discord.Interaction):
        if not owner_only(interaction.user):
            await deny_owner(interaction)
            return
        ts = store.ticket_settings(interaction.guild_id)
        cat  = f"<#{ts['category_id']}>" if ts["category_id"] else "Não configurado"
        role = f"<@&{ts['staff_role_id']}>" if ts["staff_role_id"] else "Não configurado"
        await interaction.response.send_message(
            embed=red_embed(
                f"╭ {EM['ticket']}・𝐂𝐀𝐍𝐀𝐈𝐒 𝐓𝐈𝐂𝐊𝐄𝐓 ╮",
                f"{EM['sala']} **Categoria:** {cat}\n"
                f"{EM['staff']} **Cargo suporte:** {role}\n\n"
                f"{EM['aviso']} Os tickets abrem como **canais normais** (não tópicos).\n"
                f"{EM['aviso']} Limite: **1 ticket por usuário**.",
            ),
            view=TicketConfigView(interaction.guild_id),
            ephemeral=True,
        )
