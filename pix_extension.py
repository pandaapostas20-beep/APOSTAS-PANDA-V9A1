import discord
import re
import qrcode
import io
import unicodedata
from typing import Any, Optional

EM = {
    "sucesso":  "<a:sucesso_animado:1508521643251859486>",
    "erro":     "<a:erro_animado:1508521630530535534>",
    "aviso":    "<a:alerta_staff_animado:1508521618333368484>",
    "pix":      "<:pix:1508521635735535687>",
    "relogio":  "<:relogio:1508534451154452680>",
    "preco":    "<:preco_dinheiro:1508521637056872568>",
    "staff":    "<:staff:1508521641381200022>",
}

PIX_PATTERNS = [
    ("CPF",    re.compile(r"(?<!\d)(\d{3}[\.\s]?\d{3}[\.\s]?\d{3}[-\.\s]?\d{2})(?!\d)")),
    ("CNPJ",   re.compile(r"(?<!\d)(\d{2}[\.\s]?\d{3}[\.\s]?\d{3}[\/\s]?\d{4}[-\.\s]?\d{2})(?!\d)")),
    ("Telefone", re.compile(r"(?<!\d)(\+?55\s?\(?\d{2}\)?\s?\d{4,5}[-\s]?\d{4}|\(?\d{2}\)?\s?\d{4,5}[-\s]?\d{4})(?!\d)")),
    ("E-mail", re.compile(r"(?i)([a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,})")),
    ("Chave aleatória", re.compile(r"(?i)([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")),
]


def detect_pix_key(text: str) -> Optional[tuple]:
    m = PIX_PATTERNS[4][1].search(text)
    if m:
        return (PIX_PATTERNS[4][0], m.group(1))
    m = PIX_PATTERNS[3][1].search(text)
    if m:
        return (PIX_PATTERNS[3][0], m.group(1))
    m = PIX_PATTERNS[1][1].search(text)
    if m:
        raw = m.group(1)
        if len(re.sub(r"\D", "", raw)) == 14:
            return (PIX_PATTERNS[1][0], raw)
    m = PIX_PATTERNS[2][1].search(text)
    if m:
        raw = m.group(1)
        digits = re.sub(r"\D", "", raw)
        n = len(digits)
        is_phone = n in (12, 13) or (n == 11 and digits[2] == "9") or n == 10
        if is_phone:
            return (PIX_PATTERNS[2][0], raw)
    m = PIX_PATTERNS[0][1].search(text)
    if m:
        raw = m.group(1)
        if len(re.sub(r"\D", "", raw)) == 11:
            return (PIX_PATTERNS[0][0], raw)
    return None


def _emv_field(field_id: str, value: str) -> str:
    return f"{field_id}{len(value):02d}{value}"


def _clean_text(value: str, max_len: int) -> str:
    normalized = unicodedata.normalize("NFKD", value)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii")
    ascii_text = re.sub(r"[^A-Za-z0-9 .\-]", "", ascii_text).strip().upper()
    return ascii_text[:max_len] or "PAGAMENTO"


def _crc16(payload: str) -> str:
    crc = 0xFFFF
    for char in payload.encode("utf-8"):
        crc ^= char << 8
        for _ in range(8):
            crc = (crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return f"{crc:04X}"


def build_pix_emv(pix_key: str, receiver_name: str, amount_cents: int, txid: str) -> str:
    merchant = _emv_field("00", "br.gov.bcb.pix") + _emv_field("01", pix_key.strip())
    amount = f"{amount_cents / 100:.2f}"
    payload = (
        _emv_field("00", "01")
        + _emv_field("26", merchant)
        + _emv_field("52", "0000")
        + _emv_field("53", "986")
        + _emv_field("54", amount)
        + _emv_field("58", "BR")
        + _emv_field("59", _clean_text(receiver_name, 25))
        + _emv_field("60", "SAO PAULO")
        + _emv_field("62", _emv_field("05", _clean_text(txid, 25)))
    )
    payload += "6304"
    return payload + _crc16(payload)


def make_qr_file(data: str) -> discord.File:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=14,
        border=4,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#00CC44", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return discord.File(buf, filename="pix-qrcode.png")


def cents_to_money(cents: int) -> str:
    reais = cents / 100
    return f"R$ {reais:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def setup(ctx: dict[str, Any]) -> None:
    bot   = ctx["bot"]
    store = ctx["store"]

    # 1 chave Pix por canal de aposta
    pix_gerado: dict[int, bool] = {}

    async def pix_on_message(message: discord.Message) -> None:
        # Ignorar bots e DMs
        if message.author.bot or not message.guild:
            return

        # Só canais de pagamento
        channel_name = getattr(message.channel, "name", "")
        if not channel_name.startswith("pagamento-"):
            return

        # Ignorar ADM e dono
        member = message.author
        if not isinstance(member, discord.Member):
            return

        settings = store.settings(message.guild.id)
        role_ids = {r.id for r in member.roles}

        owner_role_id = settings["owner_role_id"] if "owner_role_id" in settings.keys() else None
        admin_role_id = settings["admin_role_id"]  if "admin_role_id"  in settings.keys() else None

        if owner_role_id and owner_role_id in role_ids:
            return
        if admin_role_id and admin_role_id in role_ids:
            return
        if member.guild_permissions.administrator:
            return

        # Só 1 Pix por canal
        if pix_gerado.get(message.channel.id):
            return

        # Detectar chave Pix
        content = message.content.strip()
        if not content:
            return

        result = detect_pix_key(content)
        if not result:
            return

        tipo, chave = result

        # Buscar aposta deste canal
        bet = store.bet_by_channel(message.guild.id, message.channel.id)
        if not bet:
            return

        # Só jogadores da aposta
        if member.id not in {bet["player1_id"], bet["player2_id"]}:
            return

        # Valor = aposta x 2
        prize_cents = bet["value_cents"] * 2

        emv = build_pix_emv(chave, member.display_name, prize_cents, f"APOSTA{bet['id']}")
        qr_file = make_qr_file(emv)

        embed = discord.Embed(
            title=f"╭ {EM['pix']}・𝐏𝐈𝐗 𝐆𝐄𝐑𝐀𝐃𝐎 ╮",
            description=(
                f"{EM['staff']} **Jogador:** {member.mention}\n"
                f"{EM['pix']} **Tipo da chave:** {tipo}\n"
                f"{EM['pix']} **Chave:** `{chave}`\n"
                f"{EM['preco']} **Valor a receber:** **{cents_to_money(prize_cents)}**\n\n"
                f"{EM['relogio']} Escaneie o QR Code e confirme no seu banco."
            ),
            color=discord.Color(0x2B2D31),
        )
        embed.set_image(url="attachment://pix-qrcode.png")

        try:
            await message.channel.send(embed=embed, file=qr_file)
            pix_gerado[message.channel.id] = True
        except discord.HTTPException:
            pass

    bot.add_listener(pix_on_message, "on_message")
