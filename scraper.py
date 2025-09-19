import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import threading
import queue
import requests
from bs4 import BeautifulSoup
import csv
import time

# -------------------------
# Scrape worker (runs in background thread)
# -------------------------
def scrape_worker(start_url, out_queue, stop_event):
    """
    Worker that scrapes pages starting from start_url.
    Puts progress updates and final data into out_queue.
    Protocol:
      - ("status", text)
      - ("item", [name, price, rating])
      - ("done", None) on normal finish
      - ("error", message) on error
    """
    url = start_url
    all_books = []
    try:
        while url and not stop_event.is_set():
            out_queue.put(("status", f"Requesting {url}"))
            resp = requests.get(url, timeout=10)
            if resp.status_code != 200:
                out_queue.put(("error", f"HTTP {resp.status_code} for {url}"))
                return

            soup = BeautifulSoup(resp.text, "html.parser")
            products = soup.find_all("article", class_="product_pod")
            if not products:
                # no product found - maybe wrong site
                out_queue.put(("status", "No products found on page (stopping)."))
                break

            for product in products:
                if stop_event.is_set():
                    out_queue.put(("status", "Stop requested, exiting..."))
                    out_queue.put(("done", all_books))
                    return
                name = product.h3.a.get("title", "").strip()
                price_el = product.find("p", class_="price_color")
                price = price_el.text.strip() if price_el else ""
                rating = ""
                p = product.find("p")
                if p and p.has_attr("class"):
                    cls = p["class"]
                    # rating classes often like ["star-rating", "Three"]
                    if len(cls) > 1:
                        rating = cls[1]
                item = [name, price, rating]
                all_books.append(item)
                out_queue.put(("item", item))
                # tiny sleep so UI can show updates smoothly
                time.sleep(0.05)

            # find next page
            next_button = soup.find("li", class_="next")
            if next_button and next_button.a and next_button.a.get("href"):
                next_page = next_button.a["href"]
                # construct next page url relative to current
                if url.endswith("/"):
                    base = url.rsplit("/", 1)[0]
                else:
                    base = url.rsplit("/", 1)[0]
                # many sites use relative links; try to join simply:
                if next_page.startswith("http"):
                    url = next_page
                else:
                    # naive join, fine for books.toscrape structure
                    url = base + "/" + next_page
            else:
                url = None

        out_queue.put(("done", all_books))
    except Exception as e:
        out_queue.put(("error", str(e)))


# -------------------------
# GUI App
# -------------------------
class ScraperApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("🕸️ Web Scraper GUI")
        self.configure(bg="#f4fbff")
        self.resizable(False, False)

        # Threading/queue
        self.queue = queue.Queue()
        self.scrape_thread = None
        self.stop_event = None
        self.scraped_data = []  # list of [name, price, rating]

        # Styles
        self.title_style = {"bg": "#f4fbff", "font": ("Segoe UI", 16, "bold")}
        self.label_style = {"bg": "#f4fbff", "font": ("Segoe UI", 11)}
        self.entry_style = {"font": ("Segoe UI", 11)}
        self.btn3d = {
            "font": ("Segoe UI", 11, "bold"),
            "relief": "raised",
            "bd": 6,
            "cursor": "hand2",
            "activebackground": "#e0f3ff",
            "activeforeground": "#012a4a",
            "bg": "#47b5ff",
            "fg": "#012a4a",
            "highlightthickness": 0
        }
        self.btn_warn = {**self.btn3d, "bg": "#ff6b6b", "fg": "white", "activebackground": "#ffb3b3"}
        self.btn_ok = {**self.btn3d, "bg": "#8fe388", "fg": "#064e3b", "activebackground": "#c9f7d1"}

        # Layout
        tk.Label(self, text="Web Scraper", **self.title_style).grid(row=0, column=0, columnspan=4, pady=(10, 6))

        tk.Label(self, text="Start URL:", **self.label_style).grid(row=1, column=0, sticky="e", padx=(8,4))
        self.url_var = tk.StringVar(value="http://books.toscrape.com/catalogue/page-1.html")
        self.url_entry = tk.Entry(self, textvariable=self.url_var, width=56, **self.entry_style)
        self.url_entry.grid(row=1, column=1, columnspan=3, sticky="w", padx=(0,8), pady=6)

        # Controls
        self.load_btn = tk.Button(self, text="Load Example (Ctrl+L)", command=self.load_example, **self.btn3d, width=20)
        self.load_btn.grid(row=2, column=0, padx=8, pady=(0,8))

        self.start_btn = tk.Button(self, text="Start Scrape (Ctrl+S)", command=self.start_scrape, **self.btn_ok, width=20)
        self.start_btn.grid(row=2, column=1, padx=8, pady=(0,8))

        self.stop_btn = tk.Button(self, text="Stop", command=self.stop_scrape, **self.btn_warn, width=10)
        self.stop_btn.grid(row=2, column=2, padx=8, pady=(0,8))

        self.save_btn = tk.Button(self, text="Save CSV", command=self.save_csv, **self.btn3d, width=12)
        self.save_btn.grid(row=2, column=3, padx=8, pady=(0,8))

        # Progress & status
        self.progress = ttk.Progressbar(self, length=520, mode="indeterminate")
        self.progress.grid(row=3, column=0, columnspan=4, padx=8, pady=(2,8))
        self.status_var = tk.StringVar(value="Ready")
        tk.Label(self, textvariable=self.status_var, **self.label_style).grid(row=4, column=0, columnspan=4, pady=(0,8))

        # Preview listbox
        tk.Label(self, text="Preview (Name | Price | Rating):", **self.label_style).grid(row=5, column=0, columnspan=4, sticky="w", padx=8)
        self.preview = tk.Listbox(self, width=90, height=12, font=("Consolas", 10))
        self.preview.grid(row=6, column=0, columnspan=4, padx=8, pady=(0,12))

        # Shortcuts
        self.bind_all("<Control-s>", lambda e: self.start_scrape())
        self.bind_all("<Control-l>", lambda e: self.load_example())
        self.bind_all("<Control-c>", lambda e: self.clear_preview())

        # Start polling queue
        self.after(200, self.process_queue)

    # -------------
    # Actions
    # -------------
    def load_example(self):
        self.url_var.set("http://books.toscrape.com/catalogue/page-1.html")
        self.status_var.set("Example URL loaded.")
        self.url_entry.focus()

    def start_scrape(self):
        if self.scrape_thread and self.scrape_thread.is_alive():
            messagebox.showinfo("Already running", "A scrape is already running.")
            return
        start_url = self.url_var.get().strip()
        if not start_url:
            messagebox.showwarning("Input required", "Please enter a start URL.")
            return

        # reset
        self.scraped_data = []
        self.preview.delete(0, tk.END)
        self.status_var.set("Starting scrape...")
        self.progress.start(20)  # start indeterminate progress

        # prepare worker
        self.stop_event = threading.Event()
        self.scrape_thread = threading.Thread(target=scrape_worker, args=(start_url, self.queue, self.stop_event), daemon=True)
        self.scrape_thread.start()

        # disable start/load while running
        self.start_btn.config(state="disabled")
        self.load_btn.config(state="disabled")
        self.save_btn.config(state="disabled")

    def stop_scrape(self):
        if self.scrape_thread and self.scrape_thread.is_alive():
            self.stop_event.set()
            self.status_var.set("Stop requested, waiting for worker to finish...")
        else:
            self.status_var.set("No active scrape to stop.")

    def save_csv(self):
        if not self.scraped_data:
            messagebox.showwarning("No data", "There is no scraped data to save.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV files","*.csv"), ("All files","*.*")])
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["Name", "Price", "Rating"])
                writer.writerows(self.scraped_data)
            messagebox.showinfo("Saved", f"Data saved to {path}")
            self.status_var.set(f"Saved {len(self.scraped_data)} rows to {path}")
        except Exception as e:
            messagebox.showerror("Save error", str(e))

    def clear_preview(self):
        if self.scrape_thread and self.scrape_thread.is_alive():
            messagebox.showwarning("Running", "Cannot clear while scraping is running.")
            return
        self.scraped_data = []
        self.preview.delete(0, tk.END)
        self.status_var.set("Preview cleared.")

    # -------------
    # Queue processing (called on UI thread)
    # -------------
    def process_queue(self):
        """Poll the worker queue and update UI accordingly."""
        processed_any = False
        try:
            while True:
                item = self.queue.get_nowait()
                processed_any = True
                tag, payload = item
                if tag == "status":
                    self.status_var.set(payload)
                elif tag == "item":
                    self.scraped_data.append(payload)
                    display = f"{len(self.scraped_data):03d}: {payload[0][:60]:60} | {payload[1]:8} | {payload[2]}"
                    self.preview.insert(tk.END, display)
                    # auto-scroll
                    self.preview.yview_moveto(1.0)
                elif tag == "error":
                    self.progress.stop()
                    messagebox.showerror("Scrape error", payload)
                    self.status_var.set(f"Error: {payload}")
                    # re-enable buttons
                    self.start_btn.config(state="normal")
                    self.load_btn.config(state="normal")
                    self.save_btn.config(state="normal")
                elif tag == "done":
                    self.progress.stop()
                    # payload is the full list (optional)
                    if payload is not None and isinstance(payload, list):
                        # ensure scraped_data matches final payload
                        self.scraped_data = payload
                    self.status_var.set(f"Scrape finished. {len(self.scraped_data)} items collected.")
                    messagebox.showinfo("Done", f"Scrape finished. {len(self.scraped_data)} items collected.")
                    # re-enable buttons
                    self.start_btn.config(state="normal")
                    self.load_btn.config(state="normal")
                    self.save_btn.config(state="normal")
                # mark task done
                self.queue.task_done()
        except queue.Empty:
            pass
        # poll again
        self.after(150, self.process_queue)


if __name__ == "__main__":
    app = ScraperApp()
    app.mainloop()
