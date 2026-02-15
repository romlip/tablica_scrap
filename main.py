import requests
from bs4 import BeautifulSoup
import json
import time
import os
from datetime import datetime
import re
from urllib.parse import quote
import random
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from webdriver_manager.chrome import ChromeDriverManager
from selenium.webdriver.chrome.service import Service

# Konfiguracja
CATEGORY_SLUG = 'podzespoly-komputerowe/karty-graficzne-260019'  # Poprawny slug dla kart graficznych
HISTORY_FILE = 'offers_history.json'
CHECK_INTERVAL = 300  # 5 minut w sekundach
MAX_OFFERS = 20  # Maks ofert do rozważenia

# Filtry w URL
FILTERS = '??condition=used&buyingMode=buyNow&price_from=300&price_to=1500&order=createdAtDesc'  # Założone parametry


def extract_model(title):
    # Regex do wyodrębnienia modelu karty graficznej z tytułu
    # Obsługuje NVIDIA RTX/GTX, AMD RX, Intel Arc itp. - możesz rozszerzyć
    patterns = [
        r'(RTX|GTX|GeForce|Nvidia)?\s*(\d{4}\s*(Ti|Super|XT|FE)?)',  # NVIDIA
        r'(RX)\s*(\d{4}\s*(XT|XTX|XL)?)',  # AMD
        # r'(Arc)\s*(A\d{3})',  # Intel
        # Dodaj więcej jeśli potrzeba, np. r'(Quadro|Tesla)\s*(\w+)'
    ]
    title_lower = title.upper()
    for pattern in patterns:
        match = re.search(pattern, title_lower, re.IGNORECASE)
        if match:
            return match.group(0).upper().replace(' ', '')  # Normalizuj, np. 'RTX3080TI'
    return None  # Jeśli nie znaleziono modelu


def load_history():
    if os.path.exists(HISTORY_FILE):
        with open(HISTORY_FILE, 'r') as f:
            return json.load(f)
    return {}  # {offer_id: {'model': str, 'prices': [float]} }


def save_history(history):
    with open(HISTORY_FILE, 'w') as f:
        json.dump(history, f, indent=4)


def get_model_prices(history, model):
    all_prices = []
    for data in history.values():
        if data['model'] == model:
            all_prices.extend(data['prices'])
    return all_prices


def fetch_offers():
    base_url = f'https://allegrolokalnie.pl/oferty/{CATEGORY_SLUG}{FILTERS}'

    # Użyj Selenium do pobrania dynamicznej treści
    options = Options()
    # options.add_argument("--headless=new")          # nowsza, stabilniejsza wersja headless
    options.headless=False
    options.add_argument("--log-level=3")
    options.add_experimental_option("excludeSwitches", ["enable-logging"])

    # Automatycznie pobiera i uruchamia właściwą wersję ChromeDrivera
    service = Service(ChromeDriverManager().install())

    driver = webdriver.Chrome(service=service, options=options)
    driver.get(base_url)

    time.sleep(5)  # Czekaj na załadowanie

    soup = BeautifulSoup(driver.page_source, 'html.parser')
    # with open("debug_allegro_lokalnie.html", "w", encoding="utf-8") as f:
    #     f.write(driver.page_source)
    driver.quit()

    # Selektory - dostosuj na podstawie inspekcji strony (F12 w przeglądarce)
    product_elements = soup.select('.mlc-itembox__container')  # Założony selektor dla ofert w Allegro Lokalnie

    print("Liczba znalezionych ofert (selektor):", len(product_elements))
    print("Czy jest tytuł strony?", soup.title.string if soup.title else "Brak tytułu")
    if not product_elements:
        product_elements = soup.select('article.offer')  # Alternatywny

    offers = []
    for product in product_elements[:MAX_OFFERS]:  # Tylko 20 najnowszych
        try:
            title_elem = product.select_one('h3 a') or product.select_one('.mlc-itembox__title')
            if not title_elem:
                continue
            title = title_elem.text.strip()
            url = product.select_one('.mlc-card')['href']
            if 'https' not in url:
                url = 'https://allegrolokalnie.pl' + url
            # offer_id_match = re.search(r'/oferta/(\d+)-', url)
            # offer_id = offer_id_match.group(1) if offer_id_match else None
            offer_id_elem = soup.find('a', class_='mlc-card mlc-itembox')
            offer_id = offer_id_elem['data-card-analytics-click']
            if not offer_id:
                continue

            price_elem = product.select_one('span.price') or product.select_one('.ml-offer-price__dollars')
            if not price_elem:
                continue
            price_text = price_elem.text.strip().replace(' zł', '').replace(',', '.').replace(' ', '')
            # price_match = re.match(r'(\d+\.?\d*)', price_text)
            # if not price_match:
            #     continue
            # price = float(price_match.group(1))
            price = float(price_text)
            model = extract_model(title)
            if not model:
                continue  # Pomijaj oferty bez rozpoznanego modelu

            offers.append({'id': offer_id, 'price': price, 'title': title, 'url': url, 'model': model})
        except Exception as e:
            print(f'Błąd parsowania oferty: {e}')

    return offers


def monitor():
    history = load_history()
    current_offers = {}

    offers = fetch_offers()
    for offer in offers:
        offer_id = offer['id']
        price = offer['price']
        model = offer['model']
        current_offers[offer_id] = {'price': price, 'model': model}

        if offer_id not in history:
            history[offer_id] = {'model': model, 'prices': []}

        last_price = history[offer_id]['prices'][-1] if history[offer_id]['prices'] else None
        history[offer_id]['prices'].append(price)

    save_history(history)

    # Grupuj średnie per model
    models_avg = {}
    for offer_id, data in history.items():
        model = data['model']
        if model not in models_avg:
            models_avg[model] = get_model_prices(history, model)

    for model, prices in models_avg.items():
        if prices:
            avg_price = sum(prices) / len(prices)
            print(f"Średnia cena dla modelu {model}: {avg_price:.2f} PLN")

    # Sprawdź powiadomienia per oferta, używając średniej modelu
    for offer_id, data in current_offers.items():
        model = data['model']
        price = data['price']
        prices_list = history[offer_id]['prices']
        avg_price = sum(models_avg.get('model')) / len(models_avg[model]) if models_avg[model] else 0

        if len(prices_list) == 1:
            print(f"Nowa oferta dla modelu {model}! ID: {offer_id}, Cena: {price} PLN")
            notify()
        elif price < prices_list[-2] and price <= 0.6 * avg_price:
            print(
                f"Obniżka ceny poniżej 60% średniej dla modelu {model}! ID: {offer_id}, Nowa cena: {price} PLN (średnia: {avg_price:.2f})")
            notify()


def notify():
    print("\a")  # Sygnał dźwiękowy
    print(f"Powiadomienie: {datetime.now()}")


if __name__ == '__main__':
    while True:
        print(f"Sprawdzanie: {datetime.now()}")
        monitor()
        time.sleep(CHECK_INTERVAL)