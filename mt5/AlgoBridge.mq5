//+------------------------------------------------------------------+
//| AlgoBridge.mq5 - step 3: read-only data, orders on a DEMO         |
//| account, and the closed bars strategy bots decide on              |
//| (docs/29_MT5_BRIDGE.md)                                           |
//|                                                                  |
//| Reports this terminal's account, prices of the watched symbols,   |
//| open positions and pending orders to the Ragent backend four     |
//| times a second, answers what the reply asks for (symbol list,    |
//| closed price bars, account history), sends each closed bar a bot  |
//| runs on as it closes, and carries out the orders                  |
//| the app queued, after the app's own risk checks.                 |
//|                                                                  |
//| SAFETY (docs/29 section 2). This bridge sends an order only when: |
//|  - InpAllowTrading is true (off by default; the app cannot       |
//|    change it),                                                    |
//|  - the account is a DEMO account,                                 |
//|  - the order has not expired (a few seconds after the app made   |
//|    it) and its id was never carried out before,                  |
//|  - it is within InpMaxLotsPerOrder and InpMaxOpenPositions.       |
//| Stop loss and take profit are sent with the order, so they live  |
//| at the broker. Only OrderSend is used (not async).               |
//|                                                                  |
//| Setup:                                                           |
//|  1. Tools > Options > Expert Advisors > "Allow WebRequest for    |
//|     listed URL": add the address in InpServerUrl (no path).      |
//|  2. Attach to any chart and paste the token into InpToken.       |
//+------------------------------------------------------------------+
#property copyright "Ragent (personal use)"
#property strict
#property description "Bridge to the Ragent backend. Step 2: reads data and carries out the app's orders on a demo account only."

#define BRIDGE_VERSION "0.4.1"
#define BRIDGE_MAGIC   20261203
#define DONE_FILE      "AlgoBridge_done_ids.txt"
#define MAX_DONE_IDS   5000
#define MAX_WATCH      30
#define MAX_ROWS       1000
#define SYMBOL_CHUNK   200
#define BAR_CHUNK      1000
#define DEAL_CHUNK     500
#define BULK_TIMEOUT   10000
#define MAX_RESULTS    20
#define LIVE_BARS_MAX  10
#define MIN_ID_LENGTH  8
#define MAX_ID_LENGTH  64

input string InpServerUrl         = "http://127.0.0.1:8000"; // Backend address (no trailing slash)
input string InpToken             = "";                       // Pairing token from the app
input int    InpIntervalMs        = 250;                      // Milliseconds between check-ins (250-5000)
input int    InpTimeoutMs         = 3000;                     // Request timeout in milliseconds
input bool   InpAllowTrading      = false;                    // Carry out the app's orders (demo accounts only)
input double InpMaxLotsPerOrder   = 0.10;                     // Hard limit: largest lots in one order
input int    InpMaxOpenPositions  = 5;                        // Hard limit: positions and pending orders open together

string   g_status        = "starting";
int      g_ok_count      = 0;
int      g_fail_count    = 0;
ulong    g_last_ms       = 0;     // duration of the last check-in
datetime g_last_ok       = 0;
string   g_watch[];               // symbols the backend wants prices of
long     g_symbols_sent  = 0;     // symbols in the last list sent
long     g_bars_sent     = 0;     // bars sent since the bridge started
long     g_deals_sent    = 0;     // deals sent since the bridge started
datetime g_symbols_at    = 0;
string   g_skip_request  = "";    // a history request that failed here; not tried again
long     g_orders_done    = 0;    // orders carried out since the bridge started
long     g_orders_refused = 0;    // orders refused or rejected since the bridge started
string   g_last_order     = "none yet";
string   g_done_ids[];            // ids already carried out (kept in DONE_FILE: ids only, never the token)
string   g_results[];             // result reports not yet delivered
int      g_reply_base     = 0;    // positions and pending orders when the orders of one reply began
int      g_reply_opened   = 0;    // opening orders carried out since, counted from their trade results

//+------------------------------------------------------------------+
//| A JSON string with quotes, backslashes and control chars escaped  |
//+------------------------------------------------------------------+
string JsonText(const string value)
  {
   string out = "";
   int n = StringLen(value);
   for(int i = 0; i < n; i++)
     {
      ushort ch = StringGetCharacter(value, i);
      if(ch == '"')       out += "\\\"";
      else if(ch == '\\') out += "\\\\";
      else if(ch < 32)    out += " ";
      else                out += ShortToString(ch);
     }
   return "\"" + out + "\"";
  }

string JsonBool(const bool value) { return value ? "true" : "false"; }

//--- prices and amounts travel as strings, never as numbers
string Dec(const double value, const int digits) { return JsonText(DoubleToString(value, digits)); }

//+------------------------------------------------------------------+
//| demo / contest / real, as the backend expects                     |
//+------------------------------------------------------------------+
string TradeModeText()
  {
   long mode = AccountInfoInteger(ACCOUNT_TRADE_MODE);
   if(mode == ACCOUNT_TRADE_MODE_DEMO)    return "demo";
   if(mode == ACCOUNT_TRADE_MODE_CONTEST) return "contest";
   return "real";
  }

//+------------------------------------------------------------------+
//| netting / exchange / hedging. On the first two an account holds   |
//| one position per symbol, which the app's bot rules depend on.     |
//+------------------------------------------------------------------+
string MarginModeText()
  {
   long mode = AccountInfoInteger(ACCOUNT_MARGIN_MODE);
   if(mode == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING) return "hedging";
   if(mode == ACCOUNT_MARGIN_MODE_EXCHANGE)       return "exchange";
   return "netting";
  }

//+------------------------------------------------------------------+
//| Broker server time minus UTC, in seconds. Offsets are whole       |
//| multiples of 15 minutes, so the small error of the PC clock is    |
//| rounded away.                                                     |
//+------------------------------------------------------------------+
long ServerOffsetSeconds()
  {
   double diff = (double)(TimeTradeServer() - TimeGMT());
   return (long)(MathRound(diff / 900.0) * 900.0);
  }

//+------------------------------------------------------------------+
//| POST a JSON body. Returns the HTTP status, or -1 when the call    |
//| could not be made (g_status then says why).                       |
//+------------------------------------------------------------------+
int Post(const string path, const string body, string &reply, const int timeout_ms)
  {
   string url = InpServerUrl + path;
   string headers = "Content-Type: application/json\r\nAccept: application/json\r\n";
   uchar data[];
   int len = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 0)
      ArrayResize(data, len - 1);          // drop the terminating zero
   uchar result[];
   string result_headers = "";
   ResetLastError();
   int status = WebRequest("POST", url, headers, timeout_ms, data, result, result_headers);
   if(status == -1)
     {
      int err = GetLastError();
      if(err == 4014)
         g_status = "blocked: add " + InpServerUrl + " under Tools > Options > Expert Advisors > Allow WebRequest";
      else
         g_status = "cannot reach the backend (error " + IntegerToString(err) + "). Check the address and the network.";
      reply = "";
      return -1;
     }
   reply = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   return status;
  }

//+------------------------------------------------------------------+
//| Text for a refused call                                           |
//+------------------------------------------------------------------+
string Refusal(const string what, const int status, const string reply)
  {
   // Text from the server is never copied into the chart: only the status code and a fixed message.
   if(status == 401)
      return "the backend does not know this token (401): create or rotate it in the app";
   if(status == 429)
      return "calling too often (429): raise InpIntervalMs";
   if(status == 422)
      return what + " refused (422): the backend did not accept the request";
   if(status == 409)
      return what + " refused (409): the backend reports a conflict; see the app";
   return what + ": backend answered " + IntegerToString(status);
  }

//+------------------------------------------------------------------+
//| Total number of deals in the account history. Counting needs a    |
//| history selection, so the value is kept for 2 seconds.            |
//+------------------------------------------------------------------+
long g_deals_total = 0;
ulong g_deals_total_at = 0;

long DealsTotal()
  {
   ulong now = GetTickCount64();
   if(g_deals_total_at == 0 || now - g_deals_total_at >= 2000)
     {
      if(HistorySelect(0, TimeCurrent() + 86400))
         g_deals_total = HistoryDealsTotal();
      g_deals_total_at = now;
     }
   return g_deals_total;
  }

//+------------------------------------------------------------------+
//| Reading the reply. The backend's JSON is compact, so a key is     |
//| found as "key":                                                   |
//+------------------------------------------------------------------+
int JsonValueStart(const string text, const string key, const int from)
  {
   string needle = "\"" + key + "\":";
   int p = StringFind(text, needle, from);
   if(p < 0)
      return -1;
   return p + StringLen(needle);
  }

int HexDigit(const ushort c)
  {
   if(c >= '0' && c <= '9') return c - '0';
   if(c >= 'a' && c <= 'f') return 10 + c - 'a';
   if(c >= 'A' && c <= 'F') return 10 + c - 'A';
   return 0;
  }

//--- the string whose opening quote is at `start`; `next` is the index after its closing quote
string JsonReadString(const string text, const int start, int &next)
  {
   string out = "";
   int n = StringLen(text);
   int i = start + 1;
   while(i < n)
     {
      ushort ch = StringGetCharacter(text, i);
      if(ch == '"')
        {
         next = i + 1;
         return out;
        }
      if(ch == '\\' && i + 1 < n)
        {
         i++;
         ushort esc = StringGetCharacter(text, i);
         if(esc == 'n' || esc == 't' || esc == 'r')
            out += " ";
         else
            if(esc == 'u' && i + 4 < n)
              {
               int code = 0;
               for(int k = 1; k <= 4; k++)
                  code = code * 16 + HexDigit(StringGetCharacter(text, i + k));
               out += ShortToString((ushort)code);
               i += 4;
              }
            else
               out += ShortToString(esc);
        }
      else
         out += ShortToString(ch);
      i++;
     }
   next = n;
   return out;
  }

bool ReadStringKey(const string text, const string key, const int from, string &value)
  {
   int p = JsonValueStart(text, key, from);
   if(p < 0 || StringGetCharacter(text, p) != '"')
      return false;
   int next = 0;
   value = JsonReadString(text, p, next);
   return true;
  }

bool ReadLongKey(const string text, const string key, const int from, long &value)
  {
   int p = JsonValueStart(text, key, from);
   if(p < 0)
      return false;
   int n = StringLen(text);
   int e = p;
   while(e < n && (StringGetCharacter(text, e) == '-' || (StringGetCharacter(text, e) >= '0' && StringGetCharacter(text, e) <= '9')))
      e++;
   if(e == p)
      return false;
   value = StringToInteger(StringSubstr(text, p, e - p));
   return true;
  }

//+------------------------------------------------------------------+
//| Quotes of the watched symbols. Time is UTC in milliseconds.       |
//+------------------------------------------------------------------+
string BuildQuotes(const long offset)
  {
   string out = "[";
   int count = 0;
   for(int i = 0; i < ArraySize(g_watch) && i < MAX_WATCH; i++)
     {
      string name = g_watch[i];
      if(SymbolInfoInteger(name, SYMBOL_SELECT) == 0)
         SymbolSelect(name, true);          // quotes only flow for symbols in Market Watch
      MqlTick tick;
      if(!SymbolInfoTick(name, tick) || tick.bid <= 0 || tick.ask < tick.bid || tick.time_msc <= 0)
         continue;
      long utc_ms = tick.time_msc - offset * 1000;
      if(utc_ms < 0)
         continue;
      int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
      if(count > 0)
         out += ",";
      out += "{\"symbol\":" + JsonText(name) + ",";
      out += "\"bid\":" + Dec(tick.bid, digits) + ",";
      out += "\"ask\":" + Dec(tick.ask, digits) + ",";
      out += "\"time_msc\":" + IntegerToString(utc_ms) + ",";
      out += "\"digits\":" + IntegerToString(digits) + "}";
      count++;
     }
   return out + "]";
  }

//+------------------------------------------------------------------+
//| Open positions: a full snapshot                                   |
//+------------------------------------------------------------------+
string BuildPositions(const long offset)
  {
   string out = "[";
   int count = 0;
   int total = PositionsTotal();
   for(int i = 0; i < total && count < MAX_ROWS; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      string name = PositionGetString(POSITION_SYMBOL);
      int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
      long kind = PositionGetInteger(POSITION_TYPE);
      long opened = PositionGetInteger(POSITION_TIME_MSC) - offset * 1000;
      if(count > 0)
         out += ",";
      out += "{\"ticket\":" + IntegerToString((long)ticket) + ",";
      out += "\"symbol\":" + JsonText(name) + ",";
      out += "\"side\":" + JsonText(kind == POSITION_TYPE_BUY ? "buy" : "sell") + ",";
      out += "\"volume\":" + Dec(PositionGetDouble(POSITION_VOLUME), 4) + ",";
      out += "\"price_open\":" + Dec(PositionGetDouble(POSITION_PRICE_OPEN), digits) + ",";
      out += "\"sl\":" + Dec(PositionGetDouble(POSITION_SL), digits) + ",";
      out += "\"tp\":" + Dec(PositionGetDouble(POSITION_TP), digits) + ",";
      out += "\"price_current\":" + Dec(PositionGetDouble(POSITION_PRICE_CURRENT), digits) + ",";
      out += "\"swap\":" + Dec(PositionGetDouble(POSITION_SWAP), 2) + ",";
      out += "\"profit\":" + Dec(PositionGetDouble(POSITION_PROFIT), 2) + ",";
      out += "\"time_msc\":" + IntegerToString(opened < 0 ? 0 : opened) + ",";
      out += "\"magic\":" + IntegerToString(PositionGetInteger(POSITION_MAGIC)) + ",";
      out += "\"comment\":" + JsonText(PositionGetString(POSITION_COMMENT)) + "}";
      count++;
     }
   return out + "]";
  }

//--- only the pending kinds the backend knows; "" for any other
string PendingTypeText(const long kind)
  {
   switch((int)kind)
     {
      case ORDER_TYPE_BUY_LIMIT:       return "buy_limit";
      case ORDER_TYPE_SELL_LIMIT:      return "sell_limit";
      case ORDER_TYPE_BUY_STOP:        return "buy_stop";
      case ORDER_TYPE_SELL_STOP:       return "sell_stop";
      case ORDER_TYPE_BUY_STOP_LIMIT:  return "buy_stop_limit";
      case ORDER_TYPE_SELL_STOP_LIMIT: return "sell_stop_limit";
     }
   return "";
  }

//+------------------------------------------------------------------+
//| Pending orders: a full snapshot                                   |
//+------------------------------------------------------------------+
string BuildOrders(const long offset)
  {
   string out = "[";
   int count = 0;
   int total = OrdersTotal();
   for(int i = 0; i < total && count < MAX_ROWS; i++)
     {
      ulong ticket = OrderGetTicket(i);
      if(ticket == 0)
         continue;
      string kind = PendingTypeText(OrderGetInteger(ORDER_TYPE));
      if(kind == "")
         continue;
      string name = OrderGetString(ORDER_SYMBOL);
      int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
      long setup = OrderGetInteger(ORDER_TIME_SETUP_MSC) - offset * 1000;
      long expires = OrderGetInteger(ORDER_TIME_EXPIRATION);
      long expires_ms = expires > 0 ? (expires - offset) * 1000 : 0;
      if(count > 0)
         out += ",";
      out += "{\"ticket\":" + IntegerToString((long)ticket) + ",";
      out += "\"symbol\":" + JsonText(name) + ",";
      out += "\"type\":" + JsonText(kind) + ",";
      out += "\"volume\":" + Dec(OrderGetDouble(ORDER_VOLUME_CURRENT), 4) + ",";
      out += "\"price\":" + Dec(OrderGetDouble(ORDER_PRICE_OPEN), digits) + ",";
      out += "\"sl\":" + Dec(OrderGetDouble(ORDER_SL), digits) + ",";
      out += "\"tp\":" + Dec(OrderGetDouble(ORDER_TP), digits) + ",";
      out += "\"time_setup_msc\":" + IntegerToString(setup < 0 ? 0 : setup) + ",";
      out += "\"expiration\":" + IntegerToString(expires_ms < 0 ? 0 : expires_ms) + ",";
      out += "\"magic\":" + IntegerToString(OrderGetInteger(ORDER_MAGIC)) + ",";
      out += "\"comment\":" + JsonText(OrderGetString(ORDER_COMMENT)) + "}";
      count++;
     }
   return out + "]";
  }

//+------------------------------------------------------------------+
//| The check-in body. Money and prices are strings, never numbers.   |
//+------------------------------------------------------------------+
string BuildBody()
  {
   long offset = ServerOffsetSeconds();
   string body = "{";
   body += "\"token\":" + JsonText(InpToken) + ",";
   body += "\"bridge_version\":" + JsonText(BRIDGE_VERSION) + ",";
   body += "\"server_utc_offset_seconds\":" + IntegerToString(offset) + ",";

   body += "\"terminal\":{";
   body += "\"build\":" + IntegerToString(TerminalInfoInteger(TERMINAL_BUILD)) + ",";
   body += "\"connected\":" + JsonBool(TerminalInfoInteger(TERMINAL_CONNECTED) != 0) + ",";
   body += "\"trade_allowed\":" + JsonBool(TerminalInfoInteger(TERMINAL_TRADE_ALLOWED) != 0) + ",";
   body += "\"company\":" + JsonText(TerminalInfoString(TERMINAL_COMPANY));
   body += "},";

   body += "\"account\":{";
   body += "\"login\":" + JsonText(IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN))) + ",";
   body += "\"server\":" + JsonText(AccountInfoString(ACCOUNT_SERVER)) + ",";
   body += "\"name\":" + JsonText(AccountInfoString(ACCOUNT_NAME)) + ",";
   body += "\"currency\":" + JsonText(AccountInfoString(ACCOUNT_CURRENCY)) + ",";
   body += "\"trade_mode\":" + JsonText(TradeModeText()) + ",";
   body += "\"leverage\":" + IntegerToString(AccountInfoInteger(ACCOUNT_LEVERAGE)) + ",";
   body += "\"margin_mode\":" + JsonText(MarginModeText()) + ",";
   body += "\"balance\":" + Dec(AccountInfoDouble(ACCOUNT_BALANCE), 2) + ",";
   body += "\"equity\":" + Dec(AccountInfoDouble(ACCOUNT_EQUITY), 2) + ",";
   body += "\"margin\":" + Dec(AccountInfoDouble(ACCOUNT_MARGIN), 2) + ",";
   body += "\"margin_free\":" + Dec(AccountInfoDouble(ACCOUNT_MARGIN_FREE), 2) + ",";
   body += "\"margin_level\":" + Dec(AccountInfoDouble(ACCOUNT_MARGIN_LEVEL), 2);
   body += "},";

   body += "\"deals_total\":" + IntegerToString(DealsTotal()) + ",";
   body += "\"quotes\":" + BuildQuotes(offset) + ",";
   body += "\"positions\":" + BuildPositions(offset) + ",";
   body += "\"orders\":" + BuildOrders(offset);

   MqlTick tick;
   if(SymbolInfoTick(_Symbol, tick) && tick.bid > 0 && tick.ask >= tick.bid)
     {
      int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
      long utc_ms = tick.time_msc - offset * 1000;
      body += ",\"quote\":{";
      body += "\"symbol\":" + JsonText(_Symbol) + ",";
      body += "\"bid\":" + Dec(tick.bid, digits) + ",";
      body += "\"ask\":" + Dec(tick.ask, digits) + ",";
      body += "\"time_msc\":" + IntegerToString(utc_ms < 0 ? 0 : utc_ms) + ",";
      body += "\"digits\":" + IntegerToString(digits);
      body += "}";
     }
   body += ",\"trading\":{";
   body += "\"allowed\":" + JsonBool(InpAllowTrading) + ",";
   body += "\"max_lots_per_order\":" + Dec(InpMaxLotsPerOrder, 4) + ",";
   body += "\"max_open_positions\":" + IntegerToString(InpMaxOpenPositions < 0 ? 0 : InpMaxOpenPositions) + ",";
   body += "\"done\":" + IntegerToString(g_orders_done) + ",";
   body += "\"refused\":" + IntegerToString(g_orders_refused) + ",";
   body += "\"last\":" + JsonText(StringSubstr(g_last_order, 0, 100));
   body += "}";
   body += "}";
   return body;
  }

//+------------------------------------------------------------------+
//| Symbol list                                                       |
//+------------------------------------------------------------------+
bool SymbolUsable(const string name)
  {
   int len = StringLen(name);
   if(len < 1 || len > 50)
      return false;
   string trimmed = name;
   StringTrimLeft(trimmed);
   StringTrimRight(trimmed);
   if(trimmed != name)
      return false;
   double volume_min  = SymbolInfoDouble(name, SYMBOL_VOLUME_MIN);
   double volume_max  = SymbolInfoDouble(name, SYMBOL_VOLUME_MAX);
   double volume_step = SymbolInfoDouble(name, SYMBOL_VOLUME_STEP);
   double point       = SymbolInfoDouble(name, SYMBOL_POINT);
   int digits         = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
   return volume_min > 0 && volume_max >= volume_min && volume_step > 0 && point > 0 && digits <= 10;
  }

string Clock(const int minutes)
  {
   return StringFormat("%02d:%02d", minutes / 60, minutes % 60);
  }

//+------------------------------------------------------------------+
//| Trading sessions of a symbol, converted from broker server time   |
//| to UTC and cut at UTC midnight: {"mon":[["HH:MM","HH:MM"]],...}   |
//+------------------------------------------------------------------+
string SessionsJson(const string name, const long offset)
  {
   const int WEEK_MIN = 10080;
   string days[7] = {"sun", "mon", "tue", "wed", "thu", "fri", "sat"};
   int count[7];
   int from_min[7][10];
   int to_min[7][10];
   ArrayInitialize(count, 0);
   int shift = (int)(offset / 60);
   for(int d = 0; d < 7; d++)
      for(uint k = 0; k < 20; k++)
        {
         datetime session_from = 0, session_to = 0;
         if(!SymbolInfoSessionTrade(name, (ENUM_DAY_OF_WEEK)d, k, session_from, session_to))
            break;
         int start_local = (int)(session_from / 60);
         int length = (int)(session_to / 60) - start_local;
         if(length <= 0)
            continue;
         int s = d * 1440 + start_local - shift;
         s = ((s % WEEK_MIN) + WEEK_MIN) % WEEK_MIN;
         int e = s + length;
         while(s < e)
           {
            int day_start = (s / 1440) * 1440;
            int day = (s / 1440) % 7;
            int piece_end = MathMin(e, day_start + 1440);
            if(count[day] < 10)
              {
               from_min[day][count[day]] = s - day_start;
               to_min[day][count[day]] = piece_end - day_start;
               count[day]++;
              }
            s = piece_end;
           }
        }
   string out = "{";
   for(int d = 0; d < 7; d++)
     {
      if(d > 0)
         out += ",";
      out += "\"" + days[d] + "\":[";
      for(int r = 0; r < count[d]; r++)
        {
         if(r > 0)
            out += ",";
         out += "[\"" + Clock(from_min[d][r]) + "\",\"" + Clock(to_min[d][r]) + "\"]";
        }
      out += "]";
     }
   return out + "}";
  }

string SymbolJson(const string name, const long offset)
  {
   string out = "{";
   out += "\"name\":" + JsonText(name) + ",";
   out += "\"path\":" + JsonText(SymbolInfoString(name, SYMBOL_PATH)) + ",";
   out += "\"description\":" + JsonText(SymbolInfoString(name, SYMBOL_DESCRIPTION)) + ",";
   out += "\"digits\":" + IntegerToString(SymbolInfoInteger(name, SYMBOL_DIGITS)) + ",";
   out += "\"point\":" + Dec(SymbolInfoDouble(name, SYMBOL_POINT), 10) + ",";
   out += "\"contract_size\":" + Dec(SymbolInfoDouble(name, SYMBOL_TRADE_CONTRACT_SIZE), 8) + ",";
   out += "\"tick_size\":" + Dec(SymbolInfoDouble(name, SYMBOL_TRADE_TICK_SIZE), 10) + ",";
   out += "\"tick_value\":" + Dec(SymbolInfoDouble(name, SYMBOL_TRADE_TICK_VALUE), 8) + ",";
   out += "\"volume_min\":" + Dec(SymbolInfoDouble(name, SYMBOL_VOLUME_MIN), 8) + ",";
   out += "\"volume_max\":" + Dec(SymbolInfoDouble(name, SYMBOL_VOLUME_MAX), 8) + ",";
   out += "\"volume_step\":" + Dec(SymbolInfoDouble(name, SYMBOL_VOLUME_STEP), 8) + ",";
   out += "\"currency_base\":" + JsonText(SymbolInfoString(name, SYMBOL_CURRENCY_BASE)) + ",";
   out += "\"currency_profit\":" + JsonText(SymbolInfoString(name, SYMBOL_CURRENCY_PROFIT)) + ",";
   out += "\"currency_margin\":" + JsonText(SymbolInfoString(name, SYMBOL_CURRENCY_MARGIN)) + ",";
   out += "\"trade_mode\":" + IntegerToString(SymbolInfoInteger(name, SYMBOL_TRADE_MODE)) + ",";
   out += "\"calc_mode\":" + IntegerToString(SymbolInfoInteger(name, SYMBOL_TRADE_CALC_MODE)) + ",";
   out += "\"swap_mode\":" + IntegerToString(SymbolInfoInteger(name, SYMBOL_SWAP_MODE)) + ",";
   out += "\"swap_long\":" + Dec(SymbolInfoDouble(name, SYMBOL_SWAP_LONG), 8) + ",";
   out += "\"swap_short\":" + Dec(SymbolInfoDouble(name, SYMBOL_SWAP_SHORT), 8) + ",";
   out += "\"stops_level\":" + IntegerToString(SymbolInfoInteger(name, SYMBOL_TRADE_STOPS_LEVEL)) + ",";
   out += "\"sessions\":" + SessionsJson(name, offset);
   return out + "}";
  }

//--- start sending the broker's usable symbols: the names are collected now and the chunks of 200
//--- go out one a timer tick (StepSymbols), with a check-in between them
string g_sym_names[];
int    g_sym_next = 0;            // the next chunk to send
int    g_sym_chunks = 0;          // 0: no list is being sent

void StartSymbols()
  {
   if(g_sym_chunks > 0)
      return;                         // already sending
   int total = SymbolsTotal(false);
   ArrayResize(g_sym_names, 0, total);
   for(int i = 0; i < total; i++)
     {
      string name = SymbolName(i, false);
      if(!SymbolUsable(name))
         continue;
      int k = ArraySize(g_sym_names);
      ArrayResize(g_sym_names, k + 1, total);
      g_sym_names[k] = name;
     }
   int usable = ArraySize(g_sym_names);
   if(usable == 0)
     {
      g_status = "the terminal reports no usable symbols";
      return;
     }
   g_sym_chunks = (usable + SYMBOL_CHUNK - 1) / SYMBOL_CHUNK;
   g_sym_next = 0;
  }

void StepSymbols()
  {
   long offset = ServerOffsetSeconds();
   int usable = ArraySize(g_sym_names);
   int c = g_sym_next;
   string body = "{\"token\":" + JsonText(InpToken) + ",\"chunk\":" + IntegerToString(c);
   body += ",\"chunks\":" + IntegerToString(g_sym_chunks) + ",\"symbols\":[";
   int last = MathMin(usable, (c + 1) * SYMBOL_CHUNK);
   for(int i = c * SYMBOL_CHUNK; i < last; i++)
     {
      if(i > c * SYMBOL_CHUNK)
         body += ",";
      body += SymbolJson(g_sym_names[i], offset);
     }
   body += "]}";
   string reply = "";
   int status = Post("/api/v1/mt5/bridge/symbols", body, reply, BULK_TIMEOUT);
   if(status == -1)
      return;                         // the same chunk again at the next tick
   if(status != 200)
     {
      g_status = Refusal("symbol list", status, reply);
      g_sym_chunks = 0;               // given up; the app asks again
      return;
     }
   g_sym_next++;
   if(g_sym_next >= g_sym_chunks)
     {
      g_symbols_sent = usable;
      g_symbols_at = TimeLocal();
      g_sym_chunks = 0;
      ArrayResize(g_sym_names, 0);
     }
  }

//+------------------------------------------------------------------+
//| Price history                                                     |
//+------------------------------------------------------------------+
ENUM_TIMEFRAMES TimeframeOf(const string text)
  {
   if(text == "M1")  return PERIOD_M1;
   if(text == "M5")  return PERIOD_M5;
   if(text == "M15") return PERIOD_M15;
   if(text == "M30") return PERIOD_M30;
   if(text == "H1")  return PERIOD_H1;
   if(text == "H4")  return PERIOD_H4;
   if(text == "D1")  return PERIOD_D1;
   return PERIOD_CURRENT;
  }

//--- one chunk of bars. The HTTP status, -1 when the backend could not be reached.
int SendBarChunk(const string request_id, const int chunk, const bool done, const string bars)
  {
   string body = "{\"token\":" + JsonText(InpToken) + ",\"request_id\":" + JsonText(request_id);
   body += ",\"chunk\":" + IntegerToString(chunk) + ",\"done\":" + JsonBool(done);
   body += ",\"bars\":[" + bars + "]}";
   string reply = "";
   int status = Post("/api/v1/mt5/bridge/history", body, reply, BULK_TIMEOUT);
   if(status != -1 && status != 200)
      g_status = Refusal("price history", status, reply);
   return status;
  }

//--- a history request: the closed bars are read once and kept (g_hist_rates), then sent in chunks
//--- of 1000, one chunk a timer tick (StepHistory), so check-ins and orders go on during a long
//--- load. Only fully closed bars are sent; time is UTC.
MqlRates g_hist_rates[];
bool   g_hist_active = false;
string g_hist_id = "";
int    g_hist_count = 0;          // bars read
int    g_hist_index = 0;          // the next bar to look at
int    g_hist_chunk = 0;
int    g_hist_digits = 0;
long   g_hist_from = 0;
long   g_hist_to = 0;
long   g_hist_offset = 0;
long   g_hist_period = 0;
long   g_hist_now = 0;
long   g_hist_sent = 0;

void StartHistory(const string request_id, const string name, const string timeframe, const long from_utc, const long to_utc)
  {
   if(g_hist_active)
      return;
   ENUM_TIMEFRAMES tf = TimeframeOf(timeframe);
   if(tf == PERIOD_CURRENT)
     {
      g_status = "history request for an unknown timeframe: " + timeframe;
      g_skip_request = request_id;
      return;
     }
   if(!SymbolSelect(name, true))
     {
      g_status = "history request for a symbol this terminal does not have: " + name;
      g_skip_request = request_id;
      return;
     }
   long offset = ServerOffsetSeconds();
   datetime from_server = (datetime)(from_utc + offset);
   datetime to_server = (datetime)(to_utc + offset);
   int copied = -1;
   for(int attempt = 0; attempt < 50 && copied < 0; attempt++)
     {
      ResetLastError();
      copied = CopyRates(name, tf, from_server, to_server, g_hist_rates);
      if(copied < 0)
         Sleep(100);              // the terminal may still be loading this history
     }
   if(copied < 0)
     {
      g_status = "could not read " + name + " " + timeframe + " history (error " + IntegerToString(GetLastError()) + ")";
      g_skip_request = request_id;
      return;
     }
   g_hist_id = request_id;
   g_hist_count = copied;
   g_hist_index = 0;
   g_hist_chunk = 0;
   g_hist_digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
   g_hist_from = from_utc;
   g_hist_to = to_utc;
   g_hist_offset = offset;
   g_hist_period = (long)PeriodSeconds(tf);
   g_hist_now = (long)TimeTradeServer();
   g_hist_sent = 0;
   g_hist_active = true;
  }

void EndHistory()
  {
   g_skip_request = g_hist_id;       // done or refused: never carried out twice
   g_hist_active = false;
   ArrayFree(g_hist_rates);
  }

void StepHistory()
  {
   int from_index = g_hist_index;
   string bars = "";
   int in_chunk = 0;
   while(g_hist_index < g_hist_count && in_chunk < BAR_CHUNK)
     {
      int i = g_hist_index++;
      long opens = (long)g_hist_rates[i].time;
      if(opens + g_hist_period + 10 > g_hist_now)
         continue;                // still forming, or closed a moment ago: not sent
      long utc = opens - g_hist_offset;
      if(utc < g_hist_from || utc > g_hist_to)
         continue;
      if(in_chunk > 0)
         bars += ",";
      bars += "{\"time\":" + IntegerToString(utc) + ",";
      bars += "\"open\":" + Dec(g_hist_rates[i].open, g_hist_digits) + ",";
      bars += "\"high\":" + Dec(g_hist_rates[i].high, g_hist_digits) + ",";
      bars += "\"low\":" + Dec(g_hist_rates[i].low, g_hist_digits) + ",";
      bars += "\"close\":" + Dec(g_hist_rates[i].close, g_hist_digits) + ",";
      bars += "\"tick_volume\":" + IntegerToString(g_hist_rates[i].tick_volume) + ",";
      bars += "\"spread\":" + IntegerToString(g_hist_rates[i].spread) + "}";
      in_chunk++;
     }
   bool finished = (g_hist_index >= g_hist_count);
   int status = SendBarChunk(g_hist_id, g_hist_chunk, finished, bars);
   if(status == -1)
     {
      g_hist_index = from_index;     // the backend was not reachable: the same chunk again
      return;
     }
   if(status != 200)
     {
      EndHistory();                  // refused: not tried again
      return;
     }
   g_hist_sent += in_chunk;
   g_hist_chunk++;
   if(finished)
     {
      g_bars_sent += g_hist_sent;
      EndHistory();
     }
  }

//+------------------------------------------------------------------+
//| Live closed bars for running bots (docs/29 section 13)            |
//| The reply's want.bars lists the series bots run on. Each time a   |
//| bar has closed it is sent once, ascending, never a forming bar.   |
//| The first bar sent is the one after the latest bar the history    |
//| request already covers; a bar the app did not get is retried.     |
//+------------------------------------------------------------------+
int ObjectEnd(const string text, const int start);   // defined below, with the order code

string g_live_symbol[];
string g_live_timeframe[];
long   g_live_last[];             // opening time (server time) of the last bar sent or covered
ulong  g_live_retry_ms[];         // not before this tick count after a failed send
long   g_live_sent = 0;           // live bars sent since the bridge started

int LiveSlot(const string name, const string timeframe)
  {
   for(int i = 0; i < ArraySize(g_live_symbol); i++)
      if(g_live_symbol[i] == name && g_live_timeframe[i] == timeframe)
         return i;
   return -1;
  }

//--- the series in the reply; a series no longer wanted is forgotten
void ReadLiveWant(const string reply, const int want)
  {
   string names[], frames[];
   long lasts[];
   ArrayResize(names, 0);
   ArrayResize(frames, 0);
   ArrayResize(lasts, 0);
   long offset = ServerOffsetSeconds();
   int p = JsonValueStart(reply, "bars", want);
   if(p >= 0 && StringGetCharacter(reply, p) == '[')
     {
      int n = StringLen(reply);
      int i = p + 1;
      while(i < n && ArraySize(names) < MAX_WATCH)
        {
         ushort ch = StringGetCharacter(reply, i);
         if(ch == ']')
            break;
         if(ch == '{')
           {
            int end = ObjectEnd(reply, i);
            if(end < 0)
               break;
            string one = StringSubstr(reply, i, end - i + 1);
            string name = "", frame = "";
            if(ReadStringKey(one, "symbol", 0, name) && ReadStringKey(one, "timeframe", 0, frame)
               && TimeframeOf(frame) != PERIOD_CURRENT)
              {
               int k = ArraySize(names);
               ArrayResize(names, k + 1);
               ArrayResize(frames, k + 1);
               ArrayResize(lasts, k + 1);
               names[k] = name;
               frames[k] = frame;
               long last_utc = 0;     // the latest bar the app holds, UTC: where to start after a restart
               lasts[k] = ReadLongKey(one, "last", 0, last_utc) && last_utc > 0 ? last_utc + offset : 0;
              }
            i = end + 1;
           }
         else
            i++;
        }
     }
   string keep_symbol[], keep_timeframe[];
   long keep_last[];
   ulong keep_retry[];
   int count = ArraySize(names);
   ArrayResize(keep_symbol, count);
   ArrayResize(keep_timeframe, count);
   ArrayResize(keep_last, count);
   ArrayResize(keep_retry, count);
   for(int k = 0; k < count; k++)
     {
      keep_symbol[k] = names[k];
      keep_timeframe[k] = frames[k];
      int old = LiveSlot(names[k], frames[k]);
      keep_last[k] = old >= 0 ? g_live_last[old] : lasts[k];
      keep_retry[k] = old >= 0 ? g_live_retry_ms[old] : 0;
     }
   ArrayResize(g_live_symbol, count);
   ArrayResize(g_live_timeframe, count);
   ArrayResize(g_live_last, count);
   ArrayResize(g_live_retry_ms, count);
   for(int k = 0; k < count; k++)
     {
      g_live_symbol[k] = keep_symbol[k];
      g_live_timeframe[k] = keep_timeframe[k];
      g_live_last[k] = keep_last[k];
      g_live_retry_ms[k] = keep_retry[k];
     }
  }

string BarJson(const MqlRates &rate, const int digits, const long offset)
  {
   string bar = "{\"time\":" + IntegerToString((long)rate.time - offset) + ",";
   bar += "\"open\":" + Dec(rate.open, digits) + ",";
   bar += "\"high\":" + Dec(rate.high, digits) + ",";
   bar += "\"low\":" + Dec(rate.low, digits) + ",";
   bar += "\"close\":" + Dec(rate.close, digits) + ",";
   bar += "\"tick_volume\":" + IntegerToString(rate.tick_volume) + ",";
   bar += "\"spread\":" + IntegerToString(rate.spread) + "}";
   return bar;
  }

void SendLiveBars()
  {
   long offset = ServerOffsetSeconds();
   long now_server = (long)TimeTradeServer();
   for(int s = 0; s < ArraySize(g_live_symbol); s++)
     {
      ENUM_TIMEFRAMES tf = TimeframeOf(g_live_timeframe[s]);
      long period = (long)PeriodSeconds(tf);
      if(g_live_last[s] > 0 && now_server < g_live_last[s] + 2 * period + 1)
         continue;                    // the next bar has not closed yet
      if(GetTickCount64() < g_live_retry_ms[s])
         continue;
      if(!SymbolSelect(g_live_symbol[s], true))
         continue;
      MqlRates rates[];
      int copied;
      if(g_live_last[s] > 0)
         copied = CopyRates(g_live_symbol[s], tf, (datetime)(g_live_last[s] + period), (datetime)now_server, rates);
      else
         copied = CopyRates(g_live_symbol[s], tf, 0, 12, rates);
      if(copied <= 0)
         continue;
      int digits = (int)SymbolInfoInteger(g_live_symbol[s], SYMBOL_DIGITS);
      if(g_live_last[s] == 0)
        {
         // first sight: the history request covers bars closed 10 seconds ago or earlier
         for(int i = copied - 1; i >= 0; i--)
            if((long)rates[i].time + period + 10 <= now_server)
              {
               g_live_last[s] = (long)rates[i].time;
               break;
              }
         if(g_live_last[s] == 0)
            g_live_last[s] = (long)rates[0].time;
        }
      string bars = "";
      int count = 0;
      long newest = g_live_last[s];
      for(int i = 0; i < copied; i++)
        {
         long opens = (long)rates[i].time;
         if(opens <= g_live_last[s] || opens + period + 1 > now_server)
            continue;                 // already sent, or still forming
         if(count > 0)
            bars += ",";
         bars += BarJson(rates[i], digits, offset);
         newest = opens;
         count++;
         if(count == LIVE_BARS_MAX)
            break;                    // oldest first, at most 10 a call; the rest follows on the next timer
        }
      if(count == 0)
         continue;
      string body = "{\"token\":" + JsonText(InpToken) + ",\"symbol\":" + JsonText(g_live_symbol[s]);
      body += ",\"timeframe\":" + JsonText(g_live_timeframe[s]) + ",\"bars\":[" + bars + "]}";
      string reply = "";
      int status = Post("/api/v1/mt5/bridge/bars", body, reply, InpTimeoutMs);
      if(status == 200)
        {
         g_live_last[s] = newest;
         g_live_sent += count;
         g_bars_sent += count;
        }
      else
        {
         g_live_retry_ms[s] = GetTickCount64() + 1000;
         if(status != -1)
            g_status = Refusal("live bars", status, reply);
        }
     }
  }

//+------------------------------------------------------------------+
//| Account history                                                   |
//+------------------------------------------------------------------+
string DealTypeText(const long kind)
  {
   switch((int)kind)
     {
      case DEAL_TYPE_BUY:                      return "buy";
      case DEAL_TYPE_SELL:                     return "sell";
      case DEAL_TYPE_BALANCE:                  return "balance";
      case DEAL_TYPE_CREDIT:                   return "credit";
      case DEAL_TYPE_CHARGE:                   return "charge";
      case DEAL_TYPE_CORRECTION:               return "correction";
      case DEAL_TYPE_BONUS:                    return "bonus";
      case DEAL_TYPE_COMMISSION:               return "commission";
      case DEAL_TYPE_COMMISSION_DAILY:         return "commission_daily";
      case DEAL_TYPE_COMMISSION_MONTHLY:       return "commission_monthly";
      case DEAL_TYPE_COMMISSION_AGENT_DAILY:   return "commission_agent_daily";
      case DEAL_TYPE_COMMISSION_AGENT_MONTHLY: return "commission_agent_monthly";
      case DEAL_TYPE_INTEREST:                 return "interest";
      case DEAL_TYPE_BUY_CANCELED:             return "buy_canceled";
      case DEAL_TYPE_SELL_CANCELED:            return "sell_canceled";
      case DEAL_DIVIDEND:                      return "dividend";
      case DEAL_DIVIDEND_FRANKED:              return "dividend_franked";
      case DEAL_TAX:                           return "tax";
     }
   return "other";
  }

string DealEntryText(const long entry)
  {
   switch((int)entry)
     {
      case DEAL_ENTRY_OUT:   return "out";
      case DEAL_ENTRY_INOUT: return "inout";
      case DEAL_ENTRY_OUT_BY: return "out_by";
     }
   return "in";
  }

//--- one chunk of deals. The HTTP status, -1 when the backend could not be reached.
int SendDealChunk(const string deals)
  {
   string body = "{\"token\":" + JsonText(InpToken) + ",\"deals\":[" + deals + "]}";
   string reply = "";
   int status = Post("/api/v1/mt5/bridge/deals", body, reply, BULK_TIMEOUT);
   if(status != -1 && status != 200)
      g_status = Refusal("account history", status, reply);
   return status;
  }

//--- the deals from `from_msc` (UTC milliseconds, 0 = all), oldest first, 500 a timer tick
bool   g_deals_active = false;
long   g_deals_from = 0;
int    g_deals_index = 0;

void StartDeals(const long from_msc)
  {
   if(g_deals_active)
      return;
   g_deals_from = from_msc;
   g_deals_index = 0;
   g_deals_active = true;
  }

void StepDeals()
  {
   long offset = ServerOffsetSeconds();
   datetime from_server = g_deals_from > 0 ? (datetime)(g_deals_from / 1000 + offset) : 0;
   if(!HistorySelect(from_server, TimeCurrent() + 86400))
     {
      g_status = "could not read the account history";
      g_deals_active = false;
      return;
     }
   int total = HistoryDealsTotal();
   int from_index = g_deals_index;
   string deals = "";
   int in_chunk = 0;
   while(g_deals_index < total && in_chunk < DEAL_CHUNK)
     {
      ulong ticket = HistoryDealGetTicket(g_deals_index++);
      if(ticket == 0)
         continue;
      long utc_ms = HistoryDealGetInteger(ticket, DEAL_TIME_MSC) - offset * 1000;
      if(utc_ms < g_deals_from)
         continue;
      if(in_chunk > 0)
         deals += ",";
      deals += "{\"ticket\":" + IntegerToString((long)ticket) + ",";
      deals += "\"order\":" + IntegerToString(HistoryDealGetInteger(ticket, DEAL_ORDER)) + ",";
      deals += "\"position_id\":" + IntegerToString(HistoryDealGetInteger(ticket, DEAL_POSITION_ID)) + ",";
      deals += "\"symbol\":" + JsonText(HistoryDealGetString(ticket, DEAL_SYMBOL)) + ",";
      deals += "\"type\":" + JsonText(DealTypeText(HistoryDealGetInteger(ticket, DEAL_TYPE))) + ",";
      deals += "\"entry\":" + JsonText(DealEntryText(HistoryDealGetInteger(ticket, DEAL_ENTRY))) + ",";
      deals += "\"volume\":" + Dec(HistoryDealGetDouble(ticket, DEAL_VOLUME), 4) + ",";
      deals += "\"price\":" + Dec(HistoryDealGetDouble(ticket, DEAL_PRICE), 8) + ",";
      deals += "\"commission\":" + Dec(HistoryDealGetDouble(ticket, DEAL_COMMISSION), 2) + ",";
      deals += "\"swap\":" + Dec(HistoryDealGetDouble(ticket, DEAL_SWAP), 2) + ",";
      deals += "\"profit\":" + Dec(HistoryDealGetDouble(ticket, DEAL_PROFIT), 2) + ",";
      deals += "\"time_msc\":" + IntegerToString(utc_ms < 0 ? 0 : utc_ms) + ",";
      deals += "\"magic\":" + IntegerToString(HistoryDealGetInteger(ticket, DEAL_MAGIC)) + ",";
      deals += "\"comment\":" + JsonText(HistoryDealGetString(ticket, DEAL_COMMENT)) + "}";
      in_chunk++;
     }
   if(in_chunk > 0)
     {
      int status = SendDealChunk(deals);
      if(status == -1)
        {
         g_deals_index = from_index;     // the backend was not reachable: the same chunk again
         return;
        }
      if(status != 200)
        {
         g_deals_active = false;         // refused: the app asks again later
         return;
        }
      g_deals_sent += in_chunk;
     }
   if(g_deals_index >= total)
      g_deals_active = false;
  }

//+------------------------------------------------------------------+
//| Orders (docs/29 section 12). Nothing here is reached unless the   |
//| reply carries an order AND every refusal rule below passes.       |
//+------------------------------------------------------------------+
bool IdWasCarriedOut(const string id)
  {
   for(int i = 0; i < ArraySize(g_done_ids); i++)
      if(g_done_ids[i] == id)
         return true;
   return false;
  }

//--- an id is 8 to 64 characters; anything else is neither written nor read back
bool ValidId(const string id)
  {
   int n = StringLen(id);
   return n >= MIN_ID_LENGTH && n <= MAX_ID_LENGTH;
  }

//--- the file again, from the ids held in memory (oldest first). False when it could not be written.
bool WriteDoneFile()
  {
   int handle = FileOpen(DONE_FILE, FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(handle == INVALID_HANDLE)
      return false;
   bool ok = true;
   for(int i = 0; i < ArraySize(g_done_ids) && ok; i++)
      ok = (FileWriteString(handle, g_done_ids[i] + "\n") >= (uint)StringLen(g_done_ids[i]));
   FileFlush(handle);
   FileClose(handle);
   return ok;
  }

//--- the ids carried out before, the NEWEST kept if the file holds more than the limit; a file that
//--- was too long or had a bad line is written again, so it never stays over the limit
void LoadDoneIds()
  {
   ArrayResize(g_done_ids, 0);
   int handle = FileOpen(DONE_FILE, FILE_READ | FILE_TXT | FILE_ANSI);
   if(handle == INVALID_HANDLE)
      return;
   string all[];
   int count = 0;
   bool tidy = true;
   while(!FileIsEnding(handle))
     {
      string line = FileReadString(handle);
      StringTrimLeft(line);
      StringTrimRight(line);
      if(!ValidId(line))
        {
         if(line != "")
            tidy = false;
         continue;
        }
      ArrayResize(all, count + 1, 1024);
      all[count] = line;
      count++;
     }
   FileClose(handle);
   int first = 0;
   if(count > MAX_DONE_IDS)
     {
      first = count - MAX_DONE_IDS;
      tidy = false;
     }
   ArrayResize(g_done_ids, count - first);
   for(int i = first; i < count; i++)
      g_done_ids[i - first] = all[i];
   if(!tidy)
      WriteDoneFile();
  }

//--- remember an id before its order is sent, so a restart can never repeat it. False when it could
//--- not be written down (the write is checked and flushed): the order is then refused.
bool RememberId(const string id)
  {
   if(!ValidId(id))
      return false;
   if(ArraySize(g_done_ids) >= MAX_DONE_IDS)
     {
      // the file never grows past the limit: the oldest tenth goes and the file is written again
      int drop = MAX_DONE_IDS / 10;
      int keep = ArraySize(g_done_ids) - drop;
      for(int i = 0; i < keep; i++)
         g_done_ids[i] = g_done_ids[i + drop];
      ArrayResize(g_done_ids, keep);
      if(!WriteDoneFile())
         return false;
     }
   int handle = FileOpen(DONE_FILE, FILE_READ | FILE_WRITE | FILE_TXT | FILE_ANSI);
   if(handle == INVALID_HANDLE)
      return false;
   FileSeek(handle, 0, SEEK_END);
   uint written = FileWriteString(handle, id + "\n");
   FileFlush(handle);
   FileClose(handle);
   if(written < (uint)StringLen(id))
      return false;
   int k = ArraySize(g_done_ids);
   ArrayResize(g_done_ids, k + 1);
   g_done_ids[k] = id;
   return true;
  }

ENUM_ORDER_TYPE_FILLING FillingFor(const string name)
  {
   long modes = SymbolInfoInteger(name, SYMBOL_FILLING_MODE);
   if((modes & SYMBOL_FILLING_FOK) != 0)
      return ORDER_FILLING_FOK;
   if((modes & SYMBOL_FILLING_IOC) != 0)
      return ORDER_FILLING_IOC;
   return ORDER_FILLING_RETURN;
  }

bool OpensSomething(const string action)
  {
   return action == "market" || action == "limit" || action == "stop";
  }

//--- a price or stop the app did not send is EMPTY_VALUE; "0" is sent only to remove a stop
bool Given(const double value)
  {
   return value != EMPTY_VALUE;
  }

//--- the volume rounded DOWN to the symbol's volume step, so an order is never larger than asked
double StepVolume(const string name, const double volume)
  {
   double step = SymbolInfoDouble(name, SYMBOL_VOLUME_STEP);
   if(step <= 0)
      return volume;
   int places = 0;
   while(places < 8 && MathAbs(step * MathPow(10.0, places) - MathRound(step * MathPow(10.0, places))) > 0.000000001)
      places++;
   return NormalizeDouble(MathFloor(volume / step + 0.000000001) * step, places);
  }

//+------------------------------------------------------------------+
//| Report one order's result. A report that cannot be delivered is   |
//| kept and tried again; the app settles an order with no report.    |
//+------------------------------------------------------------------+
void QueueResult(const string id, const string outcome, const long retcode, const string message,
                 const ulong order_ticket, const ulong deal_ticket, const string price, const string volume)
  {
   string body = "{\"token\":" + JsonText(InpToken) + ",\"id\":" + JsonText(id);
   body += ",\"outcome\":" + JsonText(outcome);
   body += ",\"retcode\":" + IntegerToString(retcode);
   body += ",\"message\":" + JsonText(StringSubstr(message, 0, 190));
   body += ",\"order_ticket\":" + IntegerToString((long)order_ticket);
   body += ",\"deal_ticket\":" + IntegerToString((long)deal_ticket);
   body += ",\"price\":" + JsonText(price) + ",\"volume\":" + JsonText(volume);
   body += ",\"time_msc\":" + IntegerToString((long)TimeGMT() * 1000) + "}";
   int k = ArraySize(g_results);
   if(k >= MAX_RESULTS)
     {
      for(int i = 1; i < k; i++)
         g_results[i - 1] = g_results[i];
      k--;
     }
   ArrayResize(g_results, k + 1);
   g_results[k] = body;
  }

void FlushResults()
  {
   while(ArraySize(g_results) > 0)
     {
      string reply = "";
      int status = Post("/api/v1/mt5/bridge/order-results", g_results[0], reply, InpTimeoutMs);
      if(status == -1 || status >= 500)
         return;                         // not delivered (or the server failed): tried again at the next check-in
      int k = ArraySize(g_results);
      for(int i = 1; i < k; i++)
         g_results[i - 1] = g_results[i];
      ArrayResize(g_results, k - 1);
     }
  }

void Refuse(const string id, const string outcome, const string why)
  {
   g_orders_refused++;
   g_last_order = "refused: " + why;
   QueueResult(id, outcome, 0, why, 0, 0, "0", "0");
   Print("AlgoBridge: order ", id, " refused: ", why);
  }

//--- build and send one trade request. False (with `error`) when nothing could be sent; true
//--- when OrderSend was called, and `res` then holds the broker's answer.
bool SendTrade(const string action, const string name_in, const string side, const double volume,
               const double price_in, const double sl_in, const double tp_in, const long deviation,
               const long position_ticket, const long order_ticket, const string comment,
               MqlTradeResult &res, string &error, string &symbol_out)
  {
   MqlTradeRequest req;
   ZeroMemory(req);
   ZeroMemory(res);
   string name = name_in;
   req.magic = BRIDGE_MAGIC;
   req.comment = comment;
   req.deviation = (ulong)deviation;

   if(OpensSomething(action))
     {
      bool buy = (side == "buy");
      if(!buy && side != "sell")
        {
         error = "side must be buy or sell";
         return false;
        }
      int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
      req.symbol = name;
      req.volume = StepVolume(name, volume);
      req.sl = Given(sl_in) ? NormalizeDouble(sl_in, digits) : 0.0;
      req.tp = Given(tp_in) ? NormalizeDouble(tp_in, digits) : 0.0;
      if(action == "market")
        {
         MqlTick tick;
         if(!SymbolInfoTick(name, tick) || tick.bid <= 0 || tick.ask < tick.bid)
           {
            error = "no price for " + name;
            return false;
           }
         req.action = TRADE_ACTION_DEAL;
         req.type = buy ? ORDER_TYPE_BUY : ORDER_TYPE_SELL;
         req.price = NormalizeDouble(buy ? tick.ask : tick.bid, digits);
         req.type_filling = FillingFor(name);
        }
      else
        {
         req.action = TRADE_ACTION_PENDING;
         if(action == "limit")
            req.type = buy ? ORDER_TYPE_BUY_LIMIT : ORDER_TYPE_SELL_LIMIT;
         else
            req.type = buy ? ORDER_TYPE_BUY_STOP : ORDER_TYPE_SELL_STOP;
         req.price = Given(price_in) ? NormalizeDouble(price_in, digits) : 0.0;
         req.type_time = ORDER_TIME_GTC;
         req.type_filling = ORDER_FILLING_RETURN;
        }
     }
   else
      if(action == "modify_position")
        {
         if(position_ticket <= 0 || !PositionSelectByTicket((ulong)position_ticket))
           {
            error = "position not found";
            return false;
           }
         name = PositionGetString(POSITION_SYMBOL);
         int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
         req.action = TRADE_ACTION_SLTP;
         req.position = (ulong)position_ticket;
         req.symbol = name;
         // a stop the app did not send stays as it is; only an explicit "0" removes one
         req.sl = Given(sl_in) ? NormalizeDouble(sl_in, digits) : PositionGetDouble(POSITION_SL);
         req.tp = Given(tp_in) ? NormalizeDouble(tp_in, digits) : PositionGetDouble(POSITION_TP);
        }
      else
         if(action == "modify_order")
           {
            if(order_ticket <= 0 || !OrderSelect((ulong)order_ticket))
              {
               error = "pending order not found";
               return false;
              }
            name = OrderGetString(ORDER_SYMBOL);
            int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
            req.action = TRADE_ACTION_MODIFY;
            req.order = (ulong)order_ticket;
            req.symbol = name;
            req.price = Given(price_in) ? NormalizeDouble(price_in, digits) : OrderGetDouble(ORDER_PRICE_OPEN);
            req.sl = Given(sl_in) ? NormalizeDouble(sl_in, digits) : OrderGetDouble(ORDER_SL);
            req.tp = Given(tp_in) ? NormalizeDouble(tp_in, digits) : OrderGetDouble(ORDER_TP);
            req.type_time = ORDER_TIME_GTC;
            req.type_filling = (ENUM_ORDER_TYPE_FILLING)OrderGetInteger(ORDER_TYPE_FILLING);
           }
         else
            if(action == "cancel_order")
              {
               if(order_ticket <= 0 || !OrderSelect((ulong)order_ticket))
                 {
                  error = "pending order not found";
                  return false;
                 }
               name = OrderGetString(ORDER_SYMBOL);
               req.action = TRADE_ACTION_REMOVE;
               req.order = (ulong)order_ticket;
              }
            else
               if(action == "close_position")
                 {
                  if(position_ticket <= 0 || !PositionSelectByTicket((ulong)position_ticket))
                    {
                     error = "position not found";
                     return false;
                    }
                  name = PositionGetString(POSITION_SYMBOL);
                  bool was_buy = (PositionGetInteger(POSITION_TYPE) == POSITION_TYPE_BUY);
                  // A close is never larger than the position. On a netting or exchange account a
                  // larger deal would open the opposite position instead of closing this one.
                  double have = PositionGetDouble(POSITION_VOLUME);
                  double close_volume = StepVolume(name, volume);
                  if(close_volume <= 0 || close_volume > have + 0.0000001)
                    {
                     error = "the close volume " + DoubleToString(volume, 4) + " is more than the position's "
                             + DoubleToString(have, 4) + (AccountInfoInteger(ACCOUNT_MARGIN_MODE) == ACCOUNT_MARGIN_MODE_RETAIL_HEDGING
                                                          ? "" : " (a netting or exchange account would reverse it)");
                     return false;
                    }
                  int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
                  MqlTick tick;
                  if(!SymbolInfoTick(name, tick) || tick.bid <= 0 || tick.ask < tick.bid)
                    {
                     error = "no price for " + name;
                     return false;
                    }
                  req.action = TRADE_ACTION_DEAL;
                  req.position = (ulong)position_ticket;
                  req.symbol = name;
                  req.volume = close_volume;
                  req.type = was_buy ? ORDER_TYPE_SELL : ORDER_TYPE_BUY;
                  req.price = NormalizeDouble(was_buy ? tick.bid : tick.ask, digits);
                  req.type_filling = FillingFor(name);
                 }
               else
                 {
                  error = "unknown action " + action;
                  return false;
                 }
   symbol_out = name;
   ResetLastError();
   bool sent = OrderSend(req, res);
   if(!sent && res.retcode == 0)
     {
      error = "OrderSend failed, error " + IntegerToString(GetLastError());
      return false;
     }
   return true;
  }

//+------------------------------------------------------------------+
//| One order from the reply. The refusal rules come first, in the    |
//| order of docs/29 section 12.5; the id is written down before the  |
//| request is sent.                                                  |
//+------------------------------------------------------------------+
void CarryOut(const string one, const ulong arrived_ms)
  {
   string id = "", action = "", name = "", side = "", volume_text = "", price_text = "";
   string sl_text = "", tp_text = "", comment = "";
   long deviation = 20, position_ticket = 0, order_ticket = 0, expires_in_ms = 0;
   if(!ReadStringKey(one, "id", 0, id) || !ReadStringKey(one, "action", 0, action)
      || !ReadLongKey(one, "expires_in_ms", 0, expires_in_ms))
     {
      Print("AlgoBridge: an order in the reply could not be read and was ignored");
      return;
     }
   ReadStringKey(one, "symbol", 0, name);
   ReadStringKey(one, "side", 0, side);
   ReadStringKey(one, "volume", 0, volume_text);
   bool has_price = ReadStringKey(one, "price", 0, price_text);
   bool has_sl = ReadStringKey(one, "sl", 0, sl_text);
   bool has_tp = ReadStringKey(one, "tp", 0, tp_text);
   ReadStringKey(one, "comment", 0, comment);
   ReadLongKey(one, "deviation_points", 0, deviation);
   ReadLongKey(one, "position_ticket", 0, position_ticket);
   ReadLongKey(one, "order_ticket", 0, order_ticket);
   double volume = StringToDouble(volume_text);
   double price_value = has_price ? StringToDouble(price_text) : EMPTY_VALUE;
   double sl_value = has_sl ? StringToDouble(sl_text) : EMPTY_VALUE;
   double tp_value = has_tp ? StringToDouble(tp_text) : EMPTY_VALUE;

   // 1. the trading input is off
   if(!InpAllowTrading)
     {
      Refuse(id, "rejected", "trading is switched off in the bridge (InpAllowTrading)");
      return;
     }
   // 2. the account is not a demo account
   if(AccountInfoInteger(ACCOUNT_TRADE_MODE) != ACCOUNT_TRADE_MODE_DEMO)
     {
      Refuse(id, "rejected", "the account is not a demo account");
      return;
     }
   // 3. the order expired: nothing fires late
   if(expires_in_ms <= 0 || (long)(GetTickCount64() - arrived_ms) >= expires_in_ms)
     {
      Refuse(id, "expired", "the order expired before it could be carried out");
      return;
     }
   // 4. this id was already carried out
   if(IdWasCarriedOut(id))
     {
      Refuse(id, "rejected", "this order id was already carried out");
      return;
     }
   // 5. a limit of the bridge itself
   if(deviation < 0)
     {
      Refuse(id, "rejected", "a negative deviation is not allowed");
      return;
     }
   if(OpensSomething(action))
     {
      if(name != "")
         volume = StepVolume(name, volume);         // to the symbol's step, never up
      if(volume <= 0 || volume > InpMaxLotsPerOrder + 0.0000001)
        {
         Refuse(id, "rejected", "over the bridge's largest lots per order (" + DoubleToString(InpMaxLotsPerOrder, 4) + ")");
         return;
        }
      // the count is read again from the trade results of this reply, so several orders in one
      // reply cannot go past the limit even when the terminal's own count is a moment behind
      int open_now = MathMax(PositionsTotal() + OrdersTotal(), g_reply_base + g_reply_opened);
      if(open_now >= InpMaxOpenPositions)
        {
         Refuse(id, "rejected", "over the bridge's largest open positions (" + IntegerToString(InpMaxOpenPositions) + ")");
         return;
        }
     }
   // 6. the symbol is not found
   if(OpensSomething(action) && (name == "" || !SymbolSelect(name, true)))
     {
      Refuse(id, "rejected", "symbol not found: " + name);
      return;
     }
   if(StringLen(comment) < 4 || StringSubstr(comment, 0, 3) != "AB:")
     {
      Refuse(id, "rejected", "the order carries no id tag");
      return;
     }

   // the id is written down first; if that fails, nothing is sent
   if(!RememberId(id))
     {
      Refuse(id, "rejected", "could not record the order id; nothing was sent");
      return;
     }

   MqlTradeResult res;
   string error = "", symbol_used = name;
   bool sent = SendTrade(action, name, side, volume, price_value, sl_value, tp_value,
                         deviation, position_ticket, order_ticket, comment, res, error, symbol_used);
   if(!sent)
     {
      Refuse(id, "rejected", error);
      return;
     }
   int digits = (int)SymbolInfoInteger(symbol_used, SYMBOL_DIGITS);
   bool ok = (res.retcode == TRADE_RETCODE_DONE || res.retcode == TRADE_RETCODE_DONE_PARTIAL
              || res.retcode == TRADE_RETCODE_PLACED);
   string text = res.comment;
   if(text == "")
      text = "retcode " + IntegerToString(res.retcode);
   if(ok)
     {
      if(OpensSomething(action))
         g_reply_opened++;
      g_orders_done++;
      g_last_order = action + " " + symbol_used + " done (" + IntegerToString(res.retcode) + ")";
      QueueResult(id, "done", res.retcode, text, res.order, res.deal, DoubleToString(res.price, digits), DoubleToString(res.volume, 4));
     }
   else
     {
      g_orders_refused++;
      g_last_order = action + " " + symbol_used + " rejected: " + text;
      QueueResult(id, "rejected", res.retcode, text, res.order, res.deal, "0", "0");
     }
  }

//--- the index of the "}" that closes the object starting at `start`, or -1
int ObjectEnd(const string text, const int start)
  {
   int depth = 0;
   bool in_text = false;
   int n = StringLen(text);
   for(int i = start; i < n; i++)
     {
      ushort ch = StringGetCharacter(text, i);
      if(in_text)
        {
         if(ch == '\\')
            i++;
         else
            if(ch == '"')
               in_text = false;
         continue;
        }
      if(ch == '"')
         in_text = true;
      else
         if(ch == '{')
            depth++;
         else
            if(ch == '}')
              {
               depth--;
               if(depth == 0)
                  return i;
              }
     }
   return -1;
  }

//--- the orders in the reply, each carried out in turn. This runs before anything slow, so the
//--- 5-second expiry is spent as little as possible.
void HandleOrders(const string reply, const ulong arrived_ms)
  {
   int p = JsonValueStart(reply, "orders", 0);
   if(p < 0 || StringGetCharacter(reply, p) != '[')
      return;
   g_reply_base = PositionsTotal() + OrdersTotal();
   g_reply_opened = 0;
   int n = StringLen(reply);
   int i = p + 1;
   while(i < n)
     {
      ushort ch = StringGetCharacter(reply, i);
      if(ch == ']')
         break;
      if(ch == '{')
        {
         int end = ObjectEnd(reply, i);
         if(end < 0)
            break;
         CarryOut(StringSubstr(reply, i, end - i + 1), arrived_ms);
         i = end + 1;
        }
      else
         i++;
     }
   FlushResults();
  }

//+------------------------------------------------------------------+
//| What the reply asks for                                           |
//+------------------------------------------------------------------+
void HandleWant(const string reply)
  {
   int want = StringFind(reply, "\"want\":");
   if(want < 0)
      return;

   // watch list: names between the brackets
   ArrayResize(g_watch, 0);
   int p = JsonValueStart(reply, "watch", want);
   if(p >= 0 && StringGetCharacter(reply, p) == '[')
     {
      p++;
      int n = StringLen(reply);
      while(p < n && StringGetCharacter(reply, p) != ']')
        {
         if(StringGetCharacter(reply, p) == '"')
           {
            int next = p + 1;
            string name = JsonReadString(reply, p, next);
            int k = ArraySize(g_watch);
            if(k < MAX_WATCH)
              {
               ArrayResize(g_watch, k + 1);
               g_watch[k] = name;
              }
            p = next;
           }
         else
            p++;
        }
     }

   int s = JsonValueStart(reply, "symbols", want);
   if(s >= 0 && StringSubstr(reply, s, 4) == "true")
      StartSymbols();

   int h = JsonValueStart(reply, "history", want);
   if(h >= 0 && StringGetCharacter(reply, h) == '[' && StringGetCharacter(reply, h + 1) == '{')
     {
      string request_id = "", name = "", timeframe = "";
      long from_utc = 0, to_utc = 0;
      if(ReadStringKey(reply, "request_id", h, request_id) && ReadStringKey(reply, "symbol", h, name)
         && ReadStringKey(reply, "timeframe", h, timeframe) && ReadLongKey(reply, "from", h, from_utc)
         && ReadLongKey(reply, "to", h, to_utc) && request_id != g_skip_request)
         StartHistory(request_id, name, timeframe, from_utc, to_utc);
     }

   long deals_from = -1;
   if(ReadLongKey(reply, "deals_from_msc", want, deals_from) && deals_from >= 0)
      StartDeals(deals_from);

   ReadLiveWant(reply, want);        // the series bots run on; closed bars go out after this
  }

//--- one chunk of a long send (history, then the symbol list, then deals) a timer tick, so the
//--- connection stays online and orders are handled at every check-in while a big load runs
void StepJobs()
  {
   if(g_hist_active)
      StepHistory();
   else
      if(g_sym_chunks > 0)
         StepSymbols();
      else
         if(g_deals_active)
            StepDeals();
  }

//+------------------------------------------------------------------+
//| One check-in. Updates the status shown on the chart.              |
//+------------------------------------------------------------------+
void CheckIn()
  {
   if(StringLen(InpToken) < 20)
     {
      g_status = "no pairing token: paste the token from the app into the inputs";
      return;
     }

   string reply = "";
   FlushResults();                       // results not delivered earlier go first
   ulong started = GetTickCount64();
   int status = Post("/api/v1/mt5/bridge/check-in", BuildBody(), reply, InpTimeoutMs);
   ulong arrived = GetTickCount64();
   g_last_ms = arrived - started;

   if(status == -1)
     {
      g_fail_count++;
      return;
     }
   if(status == 200)
     {
      g_ok_count++;
      g_last_ok = TimeLocal();
      g_status = "connected";
      HandleOrders(reply, started);      // orders first: they expire in seconds, counted from the request's start
      SendLiveBars();                    // closed bars next: a bot decides on each as it arrives
      HandleWant(reply);
      return;
     }
   g_fail_count++;
   g_status = Refusal("the report", status, reply);
  }

//+------------------------------------------------------------------+
void ShowStatus()
  {
   bool demo = (AccountInfoInteger(ACCOUNT_TRADE_MODE) == ACCOUNT_TRADE_MODE_DEMO);
   string trading = "OFF (InpAllowTrading is false)";
   if(InpAllowTrading)
      trading = demo ? "ON (demo account, limits " + DoubleToString(InpMaxLotsPerOrder, 2) + " lots, "
                       + IntegerToString(InpMaxOpenPositions) + " open)"
                     : "ON but REFUSED: not a demo account";
   string text = "AlgoBridge " + BRIDGE_VERSION + " (step 3: demo orders and bots)\n";
   text += "Status: " + g_status + "\n";
   text += "Account: " + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + " | " + TradeModeText() + " | " + AccountInfoString(ACCOUNT_SERVER) + "\n";
   text += "Trading: " + trading + "\n";
   text += "Orders done/refused: " + IntegerToString(g_orders_done) + "/" + IntegerToString(g_orders_refused);
   text += " | Last order: " + StringSubstr(g_last_order, 0, 90) + "\n";
   text += "Check-ins ok/failed: " + IntegerToString(g_ok_count) + "/" + IntegerToString(g_fail_count);
   text += " | last took " + IntegerToString((long)g_last_ms) + " ms";
   if(g_last_ok > 0)
      text += " | last ok " + TimeToString(g_last_ok, TIME_SECONDS);
   text += "\nWatching: " + IntegerToString(ArraySize(g_watch)) + " symbols";
   text += " | Symbols sent: " + IntegerToString(g_symbols_sent);
   if(g_symbols_at > 0)
      text += " (at " + TimeToString(g_symbols_at, TIME_SECONDS) + ")";
   text += " | Bars sent: " + IntegerToString(g_bars_sent) + " (live " + IntegerToString(g_live_sent) + ", series "
           + IntegerToString(ArraySize(g_live_symbol)) + ")";
   text += " | Deals sent: " + IntegerToString(g_deals_sent);
   if(g_hist_active)
      text += "\nSending history: chunk " + IntegerToString(g_hist_chunk + 1) + ", bar " + IntegerToString(g_hist_index) + " of " + IntegerToString(g_hist_count);
   if(g_sym_chunks > 0)
      text += "\nSending the symbol list: chunk " + IntegerToString(g_sym_next + 1) + " of " + IntegerToString(g_sym_chunks);
   if(g_deals_active)
      text += "\nSending account history: deal " + IntegerToString(g_deals_index);
   Comment(text);
  }

//+------------------------------------------------------------------+
int OnInit()
  {
   int interval = InpIntervalMs;
   if(interval < 250)  interval = 250;
   if(interval > 5000) interval = 5000;
   if(!EventSetMillisecondTimer(interval))
     {
      Print("AlgoBridge: could not start the timer, error ", GetLastError());
      return INIT_FAILED;
     }
   if(InpAllowTrading && TradeModeText() != "demo")
      Print("AlgoBridge: trading is on but this is NOT a demo account. Every order will be refused.");
   LoadDoneIds();
   CheckIn();
   ShowStatus();
   return INIT_SUCCEEDED;
  }

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
  {
   EventKillTimer();
   Comment("");
  }

//+------------------------------------------------------------------+
void OnTimer()
  {
   CheckIn();
   StepJobs();                           // one chunk of a long send, then back to the check-in
   ShowStatus();
  }

//+------------------------------------------------------------------+
//| Required handler. The bridge works from the timer, not from ticks. |
//+------------------------------------------------------------------+
void OnTick()
  {
  }
//+------------------------------------------------------------------+
