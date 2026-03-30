#!/usr/bin/env python3
"""
Fırat's Personal Media Archive Bot
Telegram bot for storing and retrieving photos/videos with tags.
Backend: Supabase | Storage: Telegram file_id
"""

import os
import re
import random
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ConversationHandler,
    ContextTypes,
    filters,
)
from supabase import create_client, Client

# -----------------------------------------------------------------------------
# Configuration
# -----------------------------------------------------------------------------

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
ALLOWED_USER_ID = int(os.getenv("ALLOWED_USER_ID", "0"))  # Your Telegram user ID

# Conversation states
WAITING_TAGS = 1
WAITING_SEARCH = 2

# Logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Supabase client
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)


# -----------------------------------------------------------------------------
# Security Middleware
# -----------------------------------------------------------------------------

def authorized_only(func):
    """Decorator to restrict access to authorized user only."""
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id
        if ALLOWED_USER_ID and user_id != ALLOWED_USER_ID:
            await update.message.reply_text("⛔ Bu bot özel kullanım içindir.")
            return
        return await func(update, context)
    return wrapper


# -----------------------------------------------------------------------------
# Database Operations
# -----------------------------------------------------------------------------

def save_media(file_id: str, file_type: str, tags: List[str], 
               file_unique_id: str, caption: str = None) -> Dict[str, Any]:
    """Save media to Supabase with tags."""
    data = {
        "file_id": file_id,
        "file_unique_id": file_unique_id,
        "file_type": file_type,
        "tags": tags,
        "caption": caption,
        "is_favorite": False,
        "created_at": datetime.utcnow().isoformat()
    }
    result = supabase.table("media").insert(data).execute()
    return result.data[0] if result.data else None


def search_media_by_tag(query: str, partial: bool = True) -> List[Dict[str, Any]]:
    """Search media by tag (partial or exact match)."""
    all_media = supabase.table("media").select("*").execute()
    results = []
    
    query_lower = query.lower().strip()
    
    for item in all_media.data:
        tags = item.get("tags", [])
        for tag in tags:
            if partial:
                if query_lower in tag.lower():
                    results.append(item)
                    break
            else:
                if query_lower == tag.lower():
                    results.append(item)
                    break
    
    return results


def get_random_media(count: int = 1) -> List[Dict[str, Any]]:
    """Get random media items."""
    all_media = supabase.table("media").select("*").execute()
    if not all_media.data:
        return []
    return random.sample(all_media.data, min(count, len(all_media.data)))


def get_favorites() -> List[Dict[str, Any]]:
    """Get all favorite media."""
    result = supabase.table("media").select("*").eq("is_favorite", True).execute()
    return result.data


def toggle_favorite(media_id: int) -> bool:
    """Toggle favorite status of a media item."""
    current = supabase.table("media").select("is_favorite").eq("id", media_id).execute()
    if not current.data:
        return False
    
    new_status = not current.data[0]["is_favorite"]
    supabase.table("media").update({"is_favorite": new_status}).eq("id", media_id).execute()
    return new_status


def get_tag_stats() -> List[Dict[str, int]]:
    """Get tag usage statistics."""
    all_media = supabase.table("media").select("tags").execute()
    tag_counts = {}
    
    for item in all_media.data:
        for tag in item.get("tags", []):
            tag_lower = tag.lower()
            tag_counts[tag_lower] = tag_counts.get(tag_lower, 0) + 1
    
    sorted_tags = sorted(tag_counts.items(), key=lambda x: x[1], reverse=True)
    return [{"tag": tag, "count": count} for tag, count in sorted_tags]


def get_all_tags() -> List[str]:
    """Get all unique tags."""
    all_media = supabase.table("media").select("tags").execute()
    tags_set = set()
    
    for item in all_media.data:
        for tag in item.get("tags", []):
            tags_set.add(tag.lower())
    
    return sorted(list(tags_set))


def delete_media(media_id: int) -> bool:
    """Delete a media item."""
    result = supabase.table("media").delete().eq("id", media_id).execute()
    return bool(result.data)


def add_tags_to_media(media_id: int, new_tags: List[str]) -> bool:
    """Add tags to existing media."""
    current = supabase.table("media").select("tags").eq("id", media_id).execute()
    if not current.data:
        return False
    
    existing_tags = current.data[0].get("tags", [])
    updated_tags = list(set(existing_tags + [t.lower() for t in new_tags]))
    
    supabase.table("media").update({"tags": updated_tags}).eq("id", media_id).execute()
    return True


def get_media_count() -> Dict[str, int]:
    """Get total media count by type."""
    all_media = supabase.table("media").select("file_type").execute()
    
    counts = {"photo": 0, "video": 0, "total": 0}
    for item in all_media.data:
        file_type = item.get("file_type", "photo")
        counts[file_type] = counts.get(file_type, 0) + 1
        counts["total"] += 1
    
    return counts


# -----------------------------------------------------------------------------
# Bot Handlers
# -----------------------------------------------------------------------------

@authorized_only
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send welcome message with commands."""
    help_text = """
🗂 **Medya Arşivi Bot**

📸 **Yükleme:** Fotoğraf/video gönder, etiket iste

🔍 **Komutlar:**
• `/ara <etiket>` - Etiketle ara
• `/random` veya `/r` - Rastgele medya
• `/random 5` - 5 rastgele medya
• `/favoriler` - Favori medyalar
• `/etiketler` - Tüm etiketleri listele
• `/istatistik` - Etiket istatistikleri
• `/durum` - Arşiv durumu

💡 **İpucu:** Partial arama yapabilirsin. "kedi" yazarsan "kediler", "kedicik" de gelir.
"""
    await update.message.reply_text(help_text, parse_mode="Markdown")


@authorized_only
async def handle_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle incoming photo or video."""
    message = update.message
    
    if message.photo:
        file_id = message.photo[-1].file_id  # Highest resolution
        file_unique_id = message.photo[-1].file_unique_id
        file_type = "photo"
    elif message.video:
        file_id = message.video.file_id
        file_unique_id = message.video.file_unique_id
        file_type = "video"
    elif message.animation:
        file_id = message.animation.file_id
        file_unique_id = message.animation.file_unique_id
        file_type = "animation"
    elif message.document and message.document.mime_type and message.document.mime_type.startswith(("image/", "video/")):
        file_id = message.document.file_id
        file_unique_id = message.document.file_unique_id
        file_type = "document"
    else:
        return
    
    caption = message.caption or ""
    
    # Store temporarily
    context.user_data["pending_media"] = {
        "file_id": file_id,
        "file_unique_id": file_unique_id,
        "file_type": file_type,
        "caption": caption
    }
    
    await message.reply_text(
        "🏷 **Etiketleri gir** (virgülle ayır)\n\n"
        "Örnek: `kedi, sevimli, 2024`\n\n"
        "❌ İptal için /iptal",
        parse_mode="Markdown"
    )
    return WAITING_TAGS


@authorized_only
async def receive_tags(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Receive tags for pending media."""
    pending = context.user_data.get("pending_media")
    if not pending:
        await update.message.reply_text("❌ Bekleyen medya yok. Önce bir fotoğraf/video gönder.")
        return ConversationHandler.END
    
    # Parse tags
    raw_tags = update.message.text
    tags = [tag.strip().lower() for tag in raw_tags.split(",") if tag.strip()]
    
    if not tags:
        await update.message.reply_text("❌ Geçerli etiket girmedin. Tekrar dene veya /iptal")
        return WAITING_TAGS
    
    # Save to database
    saved = save_media(
        file_id=pending["file_id"],
        file_type=pending["file_type"],
        tags=tags,
        file_unique_id=pending["file_unique_id"],
        caption=pending.get("caption")
    )
    
    if saved:
        tags_display = ", ".join([f"`{t}`" for t in tags])
        await update.message.reply_text(
            f"✅ **Kaydedildi!**\n\n"
            f"🏷 Etiketler: {tags_display}\n"
            f"📝 ID: `{saved['id']}`",
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text("❌ Kaydetme hatası!")
    
    context.user_data.pop("pending_media", None)
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Cancel current operation."""
    context.user_data.pop("pending_media", None)
    await update.message.reply_text("❌ İptal edildi.")
    return ConversationHandler.END


@authorized_only
async def search_by_tag(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Search media by tag."""
    args = context.args
    if not args:
        await update.message.reply_text(
            "🔍 Kullanım: `/ara <etiket>`\n\nÖrnek: `/ara kedi`",
            parse_mode="Markdown"
        )
        return
    
    query = " ".join(args)
    results = search_media_by_tag(query, partial=True)
    
    if not results:
        await update.message.reply_text(f"❌ `{query}` için sonuç bulunamadı.", parse_mode="Markdown")
        return
    
    await update.message.reply_text(f"🔍 `{query}` için **{len(results)}** sonuç bulundu:", parse_mode="Markdown")
    
    # Send up to 10 results
    for item in results[:10]:
        await send_media_item(update, context, item)


@authorized_only
async def random_media(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Get random media."""
    args = context.args
    count = 1
    
    if args:
        try:
            count = min(int(args[0]), 10)  # Max 10
        except ValueError:
            pass
    
    results = get_random_media(count)
    
    if not results:
        await update.message.reply_text("📭 Arşiv boş!")
        return
    
    await update.message.reply_text(f"🎲 **{len(results)}** rastgele medya:", parse_mode="Markdown")
    
    for item in results:
        await send_media_item(update, context, item)


@authorized_only
async def show_favorites(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show all favorites."""
    results = get_favorites()
    
    if not results:
        await update.message.reply_text("⭐ Henüz favori yok!")
        return
    
    await update.message.reply_text(f"⭐ **{len(results)}** favori:", parse_mode="Markdown")
    
    for item in results[:10]:
        await send_media_item(update, context, item)


@authorized_only
async def list_tags(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List all unique tags."""
    tags = get_all_tags()
    
    if not tags:
        await update.message.reply_text("📭 Henüz etiket yok!")
        return
    
    tags_display = ", ".join([f"`{t}`" for t in tags])
    await update.message.reply_text(
        f"🏷 **Tüm Etiketler ({len(tags)}):**\n\n{tags_display}",
        parse_mode="Markdown"
    )


@authorized_only
async def tag_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show tag statistics."""
    stats = get_tag_stats()
    
    if not stats:
        await update.message.reply_text("📭 Henüz istatistik yok!")
        return
    
    lines = []
    for i, item in enumerate(stats[:20], 1):
        bar = "█" * min(item["count"], 10)
        lines.append(f"{i}. `{item['tag']}` {bar} ({item['count']})")
    
    await update.message.reply_text(
        f"📊 **Etiket İstatistikleri:**\n\n" + "\n".join(lines),
        parse_mode="Markdown"
    )


@authorized_only
async def archive_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show archive status."""
    counts = get_media_count()
    tags = get_all_tags()
    favorites = get_favorites()
    
    await update.message.reply_text(
        f"📊 **Arşiv Durumu**\n\n"
        f"📸 Fotoğraf: **{counts.get('photo', 0)}**\n"
        f"🎬 Video: **{counts.get('video', 0)}**\n"
        f"📁 Toplam: **{counts['total']}**\n"
        f"🏷 Etiket: **{len(tags)}**\n"
        f"⭐ Favori: **{len(favorites)}**",
        parse_mode="Markdown"
    )


async def send_media_item(update: Update, context: ContextTypes.DEFAULT_TYPE, item: Dict[str, Any]):
    """Send a media item with info and actions."""
    file_id = item["file_id"]
    file_type = item["file_type"]
    tags = item.get("tags", [])
    media_id = item["id"]
    is_favorite = item.get("is_favorite", False)
    
    tags_display = ", ".join([f"#{t}" for t in tags])
    fav_icon = "⭐" if is_favorite else "☆"
    caption = f"{fav_icon} ID: {media_id}\n🏷 {tags_display}"
    
    # Action buttons
    keyboard = [
        [
            InlineKeyboardButton(
                "⭐ Favori" if not is_favorite else "💫 Favoriden Çıkar",
                callback_data=f"fav_{media_id}"
            ),
            InlineKeyboardButton("🗑 Sil", callback_data=f"del_{media_id}")
        ]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    try:
        if file_type == "photo":
            await update.message.reply_photo(
                file_id, caption=caption, reply_markup=reply_markup
            )
        elif file_type in ("video", "animation"):
            await update.message.reply_video(
                file_id, caption=caption, reply_markup=reply_markup
            )
        else:
            await update.message.reply_document(
                file_id, caption=caption, reply_markup=reply_markup
            )
    except Exception as e:
        logger.error(f"Error sending media {media_id}: {e}")
        await update.message.reply_text(f"❌ Medya gönderilemedi (ID: {media_id})")


@authorized_only
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle inline button callbacks."""
    query = update.callback_query
    await query.answer()
    
    data = query.data
    
    if data.startswith("fav_"):
        media_id = int(data.split("_")[1])
        new_status = toggle_favorite(media_id)
        status_text = "⭐ Favorilere eklendi!" if new_status else "💫 Favorilerden çıkarıldı!"
        await query.edit_message_caption(
            caption=query.message.caption + f"\n\n{status_text}"
        )
    
    elif data.startswith("del_"):
        media_id = int(data.split("_")[1])
        keyboard = [
            [
                InlineKeyboardButton("✅ Evet, Sil", callback_data=f"confirm_del_{media_id}"),
                InlineKeyboardButton("❌ İptal", callback_data="cancel_del")
            ]
        ]
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(keyboard))
    
    elif data.startswith("confirm_del_"):
        media_id = int(data.split("_")[2])
        if delete_media(media_id):
            await query.edit_message_caption(caption="🗑 Silindi!")
        else:
            await query.edit_message_caption(caption="❌ Silme hatası!")
    
    elif data == "cancel_del":
        await query.edit_message_reply_markup(reply_markup=None)


# -----------------------------------------------------------------------------
# Main
# -----------------------------------------------------------------------------

def main():
    """Start the bot."""
    if not all([TELEGRAM_TOKEN, SUPABASE_URL, SUPABASE_KEY]):
        logger.error("Missing environment variables!")
        return
    
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    
    # Conversation handler for media upload
    conv_handler = ConversationHandler(
        entry_points=[
            MessageHandler(
                filters.PHOTO | filters.VIDEO | filters.ANIMATION | filters.Document.ALL,
                handle_media
            )
        ],
        states={
            WAITING_TAGS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_tags)
            ]
        },
        fallbacks=[CommandHandler("iptal", cancel)],
    )
    
    # Register handlers
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("yardim", start))
    app.add_handler(CommandHandler("ara", search_by_tag))
    app.add_handler(CommandHandler("random", random_media))
    app.add_handler(CommandHandler("r", random_media))
    app.add_handler(CommandHandler("favoriler", show_favorites))
    app.add_handler(CommandHandler("etiketler", list_tags))
    app.add_handler(CommandHandler("istatistik", tag_stats))
    app.add_handler(CommandHandler("durum", archive_status))
    app.add_handler(conv_handler)
    app.add_handler(CallbackQueryHandler(handle_callback))
    
    logger.info("Bot starting...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
