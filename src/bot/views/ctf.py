import asyncio
import io
from datetime import datetime

from discord import ButtonStyle, File, HTTPException, Interaction, SelectOption, ui

from src.base.config import config
from src.utils.ctf.pages import Book, Page
from src.utils.embeds import create_error_embed
from src.utils.logger import logger

PICTURE = "ctf.png"


class BookView(ui.View):
    """Turns the pages of a book. Only whoever asked for it can."""

    def __init__(self, book: Book, manifest: dict, user_id: int):
        # Discord lets a message be edited for 15 minutes after the last press
        super().__init__(timeout=600)
        self.book = book
        self.manifest = manifest
        self.user_id = user_id
        self.last: Interaction | None = None
        self.made: dict[int, list[Page]] = {}
        self.chapter = 0
        self.page = 0

        if len(book.chapters) > 1:
            self.pick.options = [SelectOption(label=c.name, value=str(i)) for i, c in enumerate(book.chapters)]
        else:
            self.remove_item(self.pick)
        self.link = ui.Button(label="Open on the site", url=book.url, row=1)

    async def show(self, ctx: Interaction):
        """Puts the current page in the reply. The interaction has to be deferred already."""
        if self.chapter not in self.made:
            # Some chapters take a while to work out, which would hold up the rest of the bot
            pages = await asyncio.to_thread(self.book.chapters[self.chapter].build)
            self.made[self.chapter] = pages
            self.page = next((i for i, p in enumerate(pages) if p.first), 0)
        pages = self.made[self.chapter]
        page = pages[self.page]
        embed = page.embed
        if embed.color is None:
            embed.color = config.colors["primary"]
        number = f"Page {self.page + 1} of {len(pages)}, " if len(pages) > 1 else ""
        embed.set_footer(text=f"{'Sample data, ' if self.manifest.get('sample') else ''}{number}stats updated".capitalize())
        embed.timestamp = datetime.fromisoformat(self.manifest["generated_at"])
        picture = await asyncio.to_thread(page.picture) if page.picture else None
        if picture:
            embed.set_image(url=f"attachment://{PICTURE}")

        for option in self.pick.options:
            option.default = option.value == str(self.chapter)
        self.back.disabled = self.page == 0
        self.next.disabled = self.page == len(pages) - 1
        for button in (self.back, self.next, self.link):
            self.remove_item(button)
            if len(pages) > 1 or button is self.link:
                self.add_item(button)
        await ctx.edit_original_response(embed=embed, attachments=[File(io.BytesIO(picture), PICTURE)] if picture else [], view=self)
        self.last = ctx

    async def interaction_check(self, ctx: Interaction) -> bool:
        if ctx.user.id == self.user_id:
            return True
        await ctx.response.send_message(embed=create_error_embed("Only whoever ran this command can turn its pages."), ephemeral=True)
        return False

    async def on_timeout(self):
        done = ui.View()
        done.add_item(ui.Button(label="Open on the site", url=self.link.url))
        try:
            if self.last:
                await self.last.edit_original_response(view=done)
        except HTTPException:
            pass  # deleted, or too old to change

    async def on_error(self, ctx: Interaction, error: Exception, item: ui.Item):
        logger.exception(f"Error in a CTF page: {error}")
        await ctx.followup.send(embed=create_error_embed("Something went wrong with that page."), ephemeral=True)

    @ui.select(placeholder="Show something else", row=0)
    async def pick(self, ctx: Interaction, select: ui.Select):
        await ctx.response.defer()
        self.chapter = int(select.values[0])
        if self.chapter in self.made:
            self.page = next((i for i, p in enumerate(self.made[self.chapter]) if p.first), 0)
        await self.show(ctx)

    @ui.button(emoji="◀️", style=ButtonStyle.secondary, row=1)
    async def back(self, ctx: Interaction, button: ui.Button):
        await ctx.response.defer()
        self.page -= 1
        await self.show(ctx)

    @ui.button(emoji="▶️", style=ButtonStyle.secondary, row=1)
    async def next(self, ctx: Interaction, button: ui.Button):
        await ctx.response.defer()
        self.page += 1
        await self.show(ctx)
