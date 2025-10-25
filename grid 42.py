import MetaTrader5 as mt5   # ไลบรารีสำหรับเชื่อมต่อ MT5
import os                   # ใช้จัดการไฟล์และโฟลเดอร์
import time                 # ใช้สำหรับ delay / sleep
import pandas as pd         # ใช้จัดการข้อมูล positions/orders
from concurrent.futures import ThreadPoolExecutor  # ใช้รันหลาย bot พร้อมกัน

# ================== คลาส GridTradingBot ==================
class GridTradingBot:
    def __init__(self, symbol, volume=0.01, n=5, profit_target=2, proportion=2):
        # กำหนดค่าพื้นฐานของ bot
        self.symbol = symbol          # คู่เงินที่จะเทรด
        self.volume = volume          # ขนาดล็อตต่อ order
        self.n = n                    # จำนวน grid orders
        self.profit_target = profit_target  # % กำไรเป้าหมาย
        self.proportion = proportion  # สัดส่วนคำนวณระยะห่าง grid
        self.ensure_symbol_loaded()   # ตรวจสอบว่า symbol ถูกโหลดใน MT5

    # ----------------------------------------
    def ensure_symbol_loaded(self, timeout=5):
        # ตรวจสอบว่ามี symbol ใน MT5 หรือไม่ ถ้าไม่มีให้เลือก
        if mt5.symbol_info(self.symbol) is None:
            mt5.symbol_select(self.symbol, True)
        t0 = time.time()
        # รอจนกว่าจะได้ tick ของ symbol (ราคาปัจจุบัน)
        while time.time() - t0 < timeout:
            if mt5.symbol_info_tick(self.symbol) is not None:
                return True
            time.sleep(0.5)
        return False

    # ----------------------------------------
    def get_tick(self, retries=5):
        # ดึงราคาล่าสุดของ symbol
        for _ in range(retries):
            tick = mt5.symbol_info_tick(self.symbol)
            if tick:
                return tick
            # ถ้าไม่ได้ tick ให้ลองเลือก symbol ใหม่และรอ
            mt5.symbol_select(self.symbol, True)
            time.sleep(0.5)
        return None

    # ----------------------------------------
    def buy_limit(self, price):
        # วาง Buy Limit order (pending order)
        req = {
            "action": mt5.TRADE_ACTION_PENDING,  # ประเภทคำสั่ง pending
            "symbol": self.symbol,               # คู่เงิน
            "volume": self.volume,               # ล็อต
            "type": mt5.ORDER_TYPE_BUY_LIMIT,    # ประเภท Buy Limit
            "price": price,                      # ราคาที่ต้องการซื้อ
            "deviation": 20,                     # Slippage
            "magic": 100,                        # รหัสบอท
            "comment": "OOP buy_limit",          # คำอธิบาย
            "type_time": mt5.ORDER_TIME_GTC,     # Good Till Cancel
            "type_filling": mt5.ORDER_FILLING_IOC,# Immediate or Cancel
        }
        mt5.order_send(req)  # ส่งคำสั่งซื้อ

    def sell_limit(self, price):
        # วาง Sell Limit order (pending order)
        req = {
            "action": mt5.TRADE_ACTION_PENDING,
            "symbol": self.symbol,
            "volume": self.volume,
            "type": mt5.ORDER_TYPE_SELL_LIMIT,   # ประเภท Sell Limit
            "price": price,
            "deviation": 20,
            "magic": 100,
            "comment": "OOP sell_limit",
            "type_time": mt5.ORDER_TIME_GTC,
            "type_filling": mt5.ORDER_FILLING_IOC,
        }
        mt5.order_send(req)

    # ----------------------------------------
    def cal_positions_df(self):
        # ดึง positions ปัจจุบันของ symbol และเก็บใน DataFrame
        pos = mt5.positions_get(symbol=self.symbol)
        if not pos:
            return pd.DataFrame()  # ถ้าไม่มี position คืนค่า empty DataFrame
        df = pd.DataFrame(list(pos), columns=pos[0]._asdict().keys())
        df['time'] = pd.to_datetime(df['time'], unit='s')  # แปลง timestamp เป็น datetime
        return df

    def cal_profit_pct(self, order_type):
        # คำนวณ % กำไรจาก positions ตาม order type (buy/sell)
        df = self.cal_positions_df()
        if df.empty:
            return 0
        df_type = df[df.type == order_type]
        if df_type.empty:
            return 0
        total_profit = df_type["profit"].sum()  # รวมกำไรทั้งหมด
        total_margin = 0
        # คำนวณ margin ของแต่ละ position
        for i in df_type.index:
            vol = df_type.loc[i, 'volume']
            open_price = df_type.loc[i, 'price_open']
            margin = mt5.order_calc_margin(order_type, self.symbol, vol, open_price)
            total_margin += margin or 0
        if total_margin == 0:
            return 0
        return (total_profit / total_margin) * 100  # คืนค่า % กำไร

    # ----------------------------------------
    def close_all(self):
        # ปิดทุก positions ของ symbol
        positions = mt5.positions_get(symbol=self.symbol)
        if not positions:
            return
        for pos in positions:
            tick = self.get_tick()
            if not tick:
                continue
            req = {
                "action": mt5.TRADE_ACTION_DEAL,  # ประเภท execute market order
                "position": pos.ticket,
                "symbol": pos.symbol,
                "volume": pos.volume,
                "type": mt5.ORDER_TYPE_BUY if pos.type == 1 else mt5.ORDER_TYPE_SELL,
                "price": tick.ask if pos.type == 1 else tick.bid,  # ราคาตลาด
                "deviation": 20,
                "magic": 100,
                "comment": "OOP close_all",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            mt5.order_send(req)

    def close_all_pending(self):
        # ลบ pending orders ทั้งหมดของ symbol
        orders = mt5.orders_get(symbol=self.symbol)
        if not orders:
            return
        for o in orders:
            mt5.order_send({
                "action": mt5.TRADE_ACTION_REMOVE,  # ลบ pending order
                "order": o.ticket
            })

    # ----------------------------------------
    def run_grid_cycle(self):
        # ดึง tick ล่าสุด
        tick = self.get_tick()
        if not tick:
            print(f"[{self.symbol}] no tick data, skipping...")
            return

        current_price_sell = tick.bid  # ราคาขาย
        current_price_buy = tick.ask   # ราคาซื้อ

        # วาง grid sell limits
        pct_change = 1
        adj = 1.2
        for i in range(self.n):
            price = ((pct_change / 10000) * current_price_sell) * adj * self.proportion + current_price_sell
            price = round(price, mt5.symbol_info(self.symbol).digits)  # ปัดตาม decimal ของ symbol
            self.sell_limit(price)
            pct_change += 1
            adj += 0.2

        # วาง grid buy limits
        pct_change_2 = -1
        adj = 1.2
        for i in range(self.n):
            price = ((pct_change_2 / 10000) * current_price_buy) * adj * self.proportion + current_price_buy
            price = round(price, mt5.symbol_info(self.symbol).digits)
            self.buy_limit(price)
            pct_change_2 -= 1
            adj += 0.2

        print(f"[{self.symbol}] grid orders placed.")

        # เฝ้าตรวจ positions จนกว่าจะถึง profit target
        while True:
            time.sleep(1)
            sell_pct = self.cal_profit_pct(mt5.ORDER_TYPE_SELL)
            buy_pct = self.cal_profit_pct(mt5.ORDER_TYPE_BUY)

            print(f"[{self.symbol}] buy_pct={buy_pct:.2f} sell_pct={sell_pct:.2f}")

            if buy_pct >= self.profit_target or sell_pct >= self.profit_target:
                print(f"[{self.symbol}] profit target reached! closing all.")
                self.close_all()           # ปิด positions
                time.sleep(0.5)
                self.close_all_pending()   # ลบ pending orders
                break

    # ----------------------------------------
    def start(self):
        # ฟังก์ชัน main loop ของ bot
        print(f"[{self.symbol}] bot started.")
        while True:
            self.run_grid_cycle()  # รัน grid cycle

# ================== MAIN ==================
os.chdir("D:\\trade")  # เปลี่ยน working directory
key = open("key.txt", "r").read().split()  # อ่าน login info
path = r"C:\Program Files\MetaTrader 5\terminal64.exe"  # path ของ MT5

# เชื่อมต่อ MT5
if not mt5.initialize(path=path, login=int(key[0]), server=key[1], password=key[2]):
    print("MT5 init failed:", mt5.last_error())
    raise SystemExit
print("MT5 connected.")

# กำหนด symbol หลายตัวที่ต้องการเทรดพร้อมกัน
symbols = ["EURUSD", "GBPUSD", "USDJPY"]
bots = [GridTradingBot(sym) for sym in symbols]  # สร้าง bot object

# รัน bot หลายตัวพร้อมกันด้วย multi-threading
with ThreadPoolExecutor(max_workers=len(symbols)) as executor:
    executor.map(lambda bot: bot.start(), bots)

mt5.shutdown()  # ปิดการเชื่อมต่อ MT5 หลังจบ
