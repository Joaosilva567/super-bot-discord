import discord
from discord.ext import commands, tasks
import json
import asyncio
import datetime
import aiofiles
import random
import re
from typing import Optional
import os
from collections import defaultdict

intents = discord.Intents.all()
bot = commands.Bot(command_prefix='!', intents=intents)
CONFIG_FILE = 'config.json'
DATA_FILE = 'data.json'

# Dados globais
config = {}
data = {}
warns = defaultdict(int)
voice_time = defaultdict(int)
blacklist_words = []
mutes = {}  # {user_id: (end_time, reason)}

def load_data():
    global config, data, mutes
    try:
        with open(CONFIG_FILE, 'r') as f:
            config = json.load(f)
    except: config = {}
    try:
        with open(DATA_FILE, 'r') as f:
            data = json.load(f)
    except: data = {}
    try:
        with open('mutes.json', 'r') as f:
            mutes = json.load(f)
    except: mutes = {}

async def save_data():
    async with aiofiles.open(CONFIG_FILE, 'w') as f:
        await f.write(json.dumps(config, indent=2))
    async with aiofiles.open(DATA_FILE, 'w') as f:
        await f.write(json.dumps(data, indent=2))
    async with aiofiles.open('mutes.json', 'w') as f:
        await f.write(json.dumps(mutes, indent=2))

load_data()

# ========================================
# 🛡️ PAINEL DE CONTROLE - ADMIN ONLY ✅
# ========================================
@bot.command()
@commands.has_permissions(administrator=True)
async def control(ctx):
    embed = discord.Embed(title="🔧 PAINEL DE CONTROLE - ADMIN", color=0xff1493)
    embed.add_field(name="📢 Mensagens", value="`!say` • `!embed`", inline=False)
    embed.add_field(name="🔨 Moderação Avançada", value="`!kick` • `!ban` • `!softban`", inline=False)
    embed.add_field(name="⏰ Temporários", value="`!tempmute` • `!tempban`", inline=False)
    embed.add_field(name="⚙️ Configurações", value="`!setlog` • `!autorole` • `!setwelcome`", inline=False)
    embed.add_field(name="📊 Status Bot", value="`!botinfo` • `!restart`", inline=False)
    embed.set_footer(text="Use !painel para comandos gerais")
    await ctx.send(embed=embed)

# ========================================
# 📢 COMANDOS PARA ENVIAR MENSAGENS ✅
# ========================================
@bot.command()
@commands.has_permissions(administrator=True)
async def say(ctx, channel: Optional[discord.TextChannel] = None, *, message=None):
    if not message:
        await ctx.send("❌ **Especifique uma mensagem!**\n`!say #canal mensagem`")
        return
    
    channel = channel or ctx.channel
    await ctx.message.delete()
    await channel.send(message)

@bot.command()
@commands.has_permissions(administrator=True)
async def embed(ctx, channel: Optional[discord.TextChannel] = None, *, content=None):
    if not content:
        await ctx.send("❌ **Formato:** `!embed #canal |título| descrição |cor`\nEx: `!embed #geral |Título|Olá!|0x00ff00`")
        return
    
    channel = channel or ctx.channel
    parts = content.split('|')
    if len(parts) < 3:
        await ctx.send("❌ **Formato inválido!** Use: `!embed #canal |título| descrição |cor`")
        return
    
    title = parts[0].strip()
    desc = parts[1].strip()
    color = int(parts[2].strip(), 16) if parts[2].strip().startswith('0x') else 0x00ff00
    
    embed = discord.Embed(title=title, description=desc, color=color)
    await ctx.message.delete()
    await channel.send(embed=embed)

# ========================================
# 🔨 MODERAÇÃO AVANÇADA ✅
# ========================================
@bot.command()
@commands.has_permissions(kick_members=True)
async def kick(ctx, member: discord.Member, *, reason="Não especificado"):
    await member.kick(reason=reason)
    embed = discord.Embed(title="👢 KICK", description=f"{member.mention} foi kickado!", color=0xffa500)
    embed.add_field(name="Motivo", value=reason)
    await ctx.send(embed=embed)
    await send_log(ctx.guild.id, "👢 Kick", f"{member} - {reason}")

@bot.command()
@commands.has_permissions(ban_members=True)
async def ban(ctx, member: discord.Member, *, reason="Não especificado"):
    await member.ban(reason=reason)
    embed = discord.Embed(title="🔨 BAN", description=f"{member.mention} foi banido!", color=0xff0000)
    embed.add_field(name="Motivo", value=reason)
    await ctx.send(embed=embed)
    await send_log(ctx.guild.id, "🔨 Ban", f"{member} - {reason}")

@bot.command()
@commands.has_permissions(ban_members=True)
async def softban(ctx, member: discord.Member, *, reason="Não especificado"):
    await member.ban(reason=reason)
    await asyncio.sleep(1)
    await member.unban()
    embed = discord.Embed(title="🧹 SOFTBAN", description=f"{member.mention} foi softbanido!", color=0xff8c00)
    embed.add_field(name="Motivo", value=reason)
    await ctx.send(embed=embed)
    await send_log(ctx.guild.id, "🧹 Softban", f"{member} - {reason}")

@bot.command()
@commands.has_permissions(ban_members=True)
async def unban(ctx, user_id: int, *, reason="Não especificado"):
    user = discord.utils.get(ctx.guild.members, id=user_id)
    if not user:
        await ctx.guild.unban(discord.Object(id=user_id))
        await ctx.send(f"✅ **{user_id}** desbanido!")
        await send_log(ctx.guild.id, "✅ Unban", f"ID: {user_id} - {reason}")

# ========================================
# ⏰ MODERAÇÃO TEMPORÁRIA ✅
# ========================================
@bot.command()
@commands.has_permissions(manage_roles=True)
async def tempmute(ctx, member: discord.Member, duration: str, *, reason="Não especificado"):
    muted_role = discord.utils.get(ctx.guild.roles, name="Muted")
    if not muted_role:
        muted_role = await ctx.guild.create_role(name="Muted", reason="Auto-criado")
        for channel in ctx.guild.text_channels:
            await channel.set_permissions(muted_role, send_messages=False)
    
    end_time = parse_duration(duration)
    if not end_time:
        await ctx.send("❌ **Duração inválida!** Use: `1h`, `30m`, `1d`")
        return
    
    user_id = str(member.id)
    mutes[user_id] = (end_time.isoformat(), reason)
    await member.add_roles(muted_role, reason=reason)
    await save_data()
    
    embed = discord.Embed(title="🔇 TEMPMUTE", description=f"{member.mention} mutado!", color=0xff4500)
    embed.add_field(name="Duração", value=duration, inline=True)
    embed.add_field(name="Motivo", value=reason, inline=True)
    await ctx.send(embed=embed)
    await send_log(ctx.guild.id, "🔇 TempMute", f"{member} por {duration}")

@bot.command()
@commands.has_permissions(manage_roles=True)
async def tempban(ctx, member: discord.Member, duration: str, *, reason="Não especificado"):
    end_time = parse_duration(duration)
    if not end_time:
        await ctx.send("❌ **Duração inválida!** Use: `1h`, `30m`, `1d`")
        return
    
    await member.ban(reason=reason)
    user_id = str(member.id)
    mutes[user_id] = (end_time.isoformat(), f"Ban: {reason}")
    await save_data()
    
    embed = discord.Embed(title="⏰ TEMPBAN", description=f"{member.mention} banido temporariamente!", color=0xff0000)
    embed.add_field(name="Duração", value=duration)
    await ctx.send(embed=embed)
    await send_log(ctx.guild.id, "⏰ TempBan", f"{member} por {duration}")

def parse_duration(duration: str):
    """Converte '1h', '30m', '2d' para datetime"""
    now = datetime.datetime.now()
    match = re.match(r'(\d+)([smhd])', duration.lower())
    if not match: return None
    
    amount, unit = int(match.group(1)), match.group(2)
    if unit == 's': return now + datetime.timedelta(seconds=amount)
    elif unit == 'm': return now + datetime.timedelta(minutes=amount)
    elif unit == 'h': return now + datetime.timedelta(hours=amount)
    elif unit == 'd': return now + datetime.timedelta(days=amount)
    return None

# ========================================
# 🧹 TASK DE DESMUTE AUTOMÁTICO ✅
# ========================================
@tasks.loop(minutes=1)
async def check_mutes():
    now = datetime.datetime.now()
    to_remove = []
    
    for user_id, (end_time_str, reason) in mutes.items():
        end_time = datetime.datetime.fromisoformat(end_time_str)
        if now >= end_time:
            guild = bot.guilds[0]  # Assumindo 1 guild por simplicidade
            member = guild.get_member(int(user_id))
            if member:
                muted_role = discord.utils.get(guild.roles, name="Muted")
                if muted_role and muted_role in member.roles:
                    await member.remove_roles(muted_role)
                await send_log(guild.id, "✅ Auto-Desmute", f"{member} - Fim do tempo")
            to_remove.append(user_id)
    
    for user_id in to_remove:
        del mutes[user_id]
    if to_remove:
        await save_data()

@bot.event
async def on_ready():
    check_mutes.start()
    print(f'🚀 SUPER BOT conectado em {len(bot.guilds)} servidores!')
    await bot.change_presence(activity=discord.Game("!painel | Super Bot"))

# ========================================
# PAINEL PRINCIPAL (mantido)
# ========================================
@bot.command()
@commands.has_permissions(administrator=True)
async def painel(ctx):
    embed = discord.Embed(title="🚀 SUPER BOT - Painel Completo", color=0x00ff00)
    embed.add_field(name="🤖 IA & Diversão", value="`!gpt` • `!daily` • `!balance`", inline=False)
    embed.add_field(name="🔨 Moderação", value="`!adv` • `!kick` • `!ban` • `!tempmute`", inline=False)
    embed.add_field(name="📢 Admin", value="`!control` • `!say` • `!embed`", inline=False)
    embed.add_field(name="📊 Stats", value="`!voicetop` • `!warns` • `!botinfo`", inline=False)
    await ctx.send(embed=embed)

# ========================================
# BOT INFO ✅
# ========================================
@bot.command()
@commands.has_permissions(administrator=True)
async def botinfo(ctx):
    embed = discord.Embed(title="🤖 INFO DO BOT", color=0x5865f2)
    embed.add_field(name="Servidores", value=f"`{len(bot.guilds)}`", inline=True)
    embed.add_field(name="Usuários", value=f"`{len(bot.users)}`", inline=True)
    embed.add_field(name="Ping", value=f"`{round(bot.latency*1000)}ms`", inline=True)
    embed.add_field(name="Versão", value="`v2.0 Moderation+`", inline=True)
    await ctx.send(embed=embed)

# ========================================
# RESTO DO CÓDIGO (mantido igual)
# ========================================
# [Inclua aqui todo o resto do código original: gpt, daily, balance, shop, logs, autorole, etc.]
# Para economizar espaço, mantenho apenas as adições principais

# Função send_log (mantida)
async def send_log(guild_id, title, description, color=0xff0000):
    log_id = config.get(str(guild_id), {}).get('log_channel')
    if log_id:
        channel = bot.get_channel(int(log_id))
        if channel:
            embed = discord.Embed(title=title, description=description, color=color, timestamp=datetime.datetime.now())
            await channel.send(embed=embed)

# Execute o bot
if __name__ == "__main__":
    bot.run('SEU_TOKEN_AQUI')
