//+------------------------------------------------------------------+
//| AlgoBridge.mq5 - step 1: read-only broker data                    |
//| (docs/29_MT5_BRIDGE.md)                                           |
//|                                                                  |
//| Reports this terminal's account, prices of the watched symbols,   |
//| open positions and pending orders to the Ragent backend about    |
//| twice a second, and answers what the reply asks for: the symbol  |
//| list, closed price bars, and account history.                    |
//| THIS VERSION ONLY READS. IT HAS NO CODE THAT SENDS, CHANGES OR   |
//| CLOSES AN ORDER.                                                 |
//|                                                                  |
//| Setup:                                                           |
//|  1. Tools > Options > Expert Advisors > "Allow WebRequest for    |
//|     listed URL": add the address in InpServerUrl (no path).      |
//|  2. Attach to any chart and paste the token into InpToken.       |
//+------------------------------------------------------------------+
#property copyright "Ragent (personal use)"
#property strict
#property description "Bridge to the Ragent backend. Step 1: reads symbols, prices, positions, orders, history. Places no orders."

#define BRIDGE_VERSION "0.2.0"
#define MAX_WATCH      30
#define MAX_ROWS       1000
#define SYMBOL_CHUNK   200
#define BAR_CHUNK      1000
#define DEAL_CHUNK     500
#define BULK_TIMEOUT   10000

input string InpServerUrl    = "http://127.0.0.1:8000"; // Backend address (no trailing slash)
input string InpToken        = "";                       // Pairing token from the app
input int    InpIntervalMs   = 500;                      // Milliseconds between check-ins (250-5000)
input int    InpTimeoutMs    = 3000;                     // Request timeout in milliseconds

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
   if(status == 401)
      return "the backend does not know this token: create or rotate it in the app";
   if(status == 429)
      return "calling too often: raise InpIntervalMs";
   if(status == 422)
      return what + " refused (422): " + StringSubstr(reply, 0, 160);
   if(status == 409)
     {
      // the backend's own words, e.g. "this connection belongs to account X; create a new connection"
      string key = "\"message\":\"";
      int p = StringFind(reply, key);
      if(p >= 0)
        {
         int from = p + StringLen(key);
         int to = StringFind(reply, "\"", from);
         if(to > from)
            return StringSubstr(reply, from, MathMin(to - from, 200));
        }
     }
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

//--- send every usable symbol of the broker, in chunks of 200
bool SendSymbols()
  {
   long offset = ServerOffsetSeconds();
   int total = SymbolsTotal(false);
   string names[];
   ArrayResize(names, 0, total);
   for(int i = 0; i < total; i++)
     {
      string name = SymbolName(i, false);
      if(!SymbolUsable(name))
         continue;
      int k = ArraySize(names);
      ArrayResize(names, k + 1, total);
      names[k] = name;
     }
   int usable = ArraySize(names);
   if(usable == 0)
     {
      g_status = "the terminal reports no usable symbols";
      return false;
     }
   int chunks = (usable + SYMBOL_CHUNK - 1) / SYMBOL_CHUNK;
   for(int c = 0; c < chunks; c++)
     {
      string body = "{\"token\":" + JsonText(InpToken) + ",\"chunk\":" + IntegerToString(c);
      body += ",\"chunks\":" + IntegerToString(chunks) + ",\"symbols\":[";
      int last = MathMin(usable, (c + 1) * SYMBOL_CHUNK);
      for(int i = c * SYMBOL_CHUNK; i < last; i++)
        {
         if(i > c * SYMBOL_CHUNK)
            body += ",";
         body += SymbolJson(names[i], offset);
        }
      body += "]}";
      string reply = "";
      int status = Post("/api/v1/mt5/bridge/symbols", body, reply, BULK_TIMEOUT);
      if(status == -1)
         return false;
      if(status != 200)
        {
         g_status = Refusal("symbol list", status, reply);
         return false;
        }
     }
   g_symbols_sent = usable;
   g_symbols_at = TimeLocal();
   return true;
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

bool SendBarChunk(const string request_id, const int chunk, const bool done, const string bars)
  {
   string body = "{\"token\":" + JsonText(InpToken) + ",\"request_id\":" + JsonText(request_id);
   body += ",\"chunk\":" + IntegerToString(chunk) + ",\"done\":" + JsonBool(done);
   body += ",\"bars\":[" + bars + "]}";
   string reply = "";
   int status = Post("/api/v1/mt5/bridge/history", body, reply, BULK_TIMEOUT);
   if(status == -1)
      return false;
   if(status != 200)
     {
      g_status = Refusal("price history", status, reply);
      return false;
     }
   return true;
  }

//--- carry out one history request. Only fully closed bars are sent; time is UTC.
void SendHistory(const string request_id, const string name, const string timeframe, const long from_utc, const long to_utc)
  {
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
   MqlRates rates[];
   int copied = -1;
   for(int attempt = 0; attempt < 50 && copied < 0; attempt++)
     {
      ResetLastError();
      copied = CopyRates(name, tf, from_server, to_server, rates);
      if(copied < 0)
         Sleep(100);              // the terminal may still be loading this history
     }
   if(copied < 0)
     {
      g_status = "could not read " + name + " " + timeframe + " history (error " + IntegerToString(GetLastError()) + ")";
      g_skip_request = request_id;
      return;
     }
   int digits = (int)SymbolInfoInteger(name, SYMBOL_DIGITS);
   long period = (long)PeriodSeconds(tf);
   long now_server = (long)TimeTradeServer();
   string bars = "";
   int in_chunk = 0, chunk = 0;
   long sent = 0;
   for(int i = 0; i < copied; i++)
     {
      long opens = (long)rates[i].time;
      if(opens + period + 10 > now_server)
         continue;                // still forming, or closed a moment ago: not sent
      long utc = opens - offset;
      if(utc < from_utc || utc > to_utc)
         continue;
      if(in_chunk > 0)
         bars += ",";
      bars += "{\"time\":" + IntegerToString(utc) + ",";
      bars += "\"open\":" + Dec(rates[i].open, digits) + ",";
      bars += "\"high\":" + Dec(rates[i].high, digits) + ",";
      bars += "\"low\":" + Dec(rates[i].low, digits) + ",";
      bars += "\"close\":" + Dec(rates[i].close, digits) + ",";
      bars += "\"tick_volume\":" + IntegerToString(rates[i].tick_volume) + ",";
      bars += "\"spread\":" + IntegerToString(rates[i].spread) + "}";
      in_chunk++;
      sent++;
      if(in_chunk == BAR_CHUNK)
        {
         if(!SendBarChunk(request_id, chunk, false, bars))
           {
            g_skip_request = request_id;
            return;
           }
         chunk++;
         in_chunk = 0;
         bars = "";
        }
     }
   if(!SendBarChunk(request_id, chunk, true, bars))
     {
      g_skip_request = request_id;
      return;
     }
   g_bars_sent += sent;
   g_skip_request = request_id;   // done: never carried out twice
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

bool SendDealChunk(const string deals)
  {
   string body = "{\"token\":" + JsonText(InpToken) + ",\"deals\":[" + deals + "]}";
   string reply = "";
   int status = Post("/api/v1/mt5/bridge/deals", body, reply, BULK_TIMEOUT);
   if(status == -1)
      return false;
   if(status != 200)
     {
      g_status = Refusal("account history", status, reply);
      return false;
     }
   return true;
  }

//--- send the deals from `from_msc` (UTC milliseconds, 0 = all), oldest first, 500 at a time
void SendDeals(const long from_msc)
  {
   long offset = ServerOffsetSeconds();
   datetime from_server = from_msc > 0 ? (datetime)(from_msc / 1000 + offset) : 0;
   if(!HistorySelect(from_server, TimeCurrent() + 86400))
     {
      g_status = "could not read the account history";
      return;
     }
   int total = HistoryDealsTotal();
   string deals = "";
   int in_chunk = 0;
   long sent = 0;
   for(int i = 0; i < total; i++)
     {
      ulong ticket = HistoryDealGetTicket(i);
      if(ticket == 0)
         continue;
      long utc_ms = HistoryDealGetInteger(ticket, DEAL_TIME_MSC) - offset * 1000;
      if(utc_ms < from_msc)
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
      sent++;
      if(in_chunk == DEAL_CHUNK)
        {
         if(!SendDealChunk(deals))
            return;
         in_chunk = 0;
         deals = "";
        }
     }
   if(in_chunk > 0 && !SendDealChunk(deals))
      return;
   g_deals_sent += sent;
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
      SendSymbols();

   int h = JsonValueStart(reply, "history", want);
   if(h >= 0 && StringGetCharacter(reply, h) == '[' && StringGetCharacter(reply, h + 1) == '{')
     {
      string request_id = "", name = "", timeframe = "";
      long from_utc = 0, to_utc = 0;
      if(ReadStringKey(reply, "request_id", h, request_id) && ReadStringKey(reply, "symbol", h, name)
         && ReadStringKey(reply, "timeframe", h, timeframe) && ReadLongKey(reply, "from", h, from_utc)
         && ReadLongKey(reply, "to", h, to_utc) && request_id != g_skip_request)
         SendHistory(request_id, name, timeframe, from_utc, to_utc);
     }

   long deals_from = -1;
   if(ReadLongKey(reply, "deals_from_msc", want, deals_from) && deals_from >= 0)
      SendDeals(deals_from);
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
   ulong started = GetTickCount64();
   int status = Post("/api/v1/mt5/bridge/check-in", BuildBody(), reply, InpTimeoutMs);
   g_last_ms = GetTickCount64() - started;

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
      HandleWant(reply);
      return;
     }
   g_fail_count++;
   g_status = Refusal("the report", status, reply);
  }

//+------------------------------------------------------------------+
void ShowStatus()
  {
   string text = "AlgoBridge " + BRIDGE_VERSION + " (step 1: reads only, no orders)\n";
   text += "Status: " + g_status + "\n";
   text += "Account: " + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + " | " + TradeModeText() + " | " + AccountInfoString(ACCOUNT_SERVER) + "\n";
   text += "Check-ins ok/failed: " + IntegerToString(g_ok_count) + "/" + IntegerToString(g_fail_count);
   text += " | last took " + IntegerToString((long)g_last_ms) + " ms";
   if(g_last_ok > 0)
      text += " | last ok " + TimeToString(g_last_ok, TIME_SECONDS);
   text += "\nWatching: " + IntegerToString(ArraySize(g_watch)) + " symbols";
   text += " | Symbols sent: " + IntegerToString(g_symbols_sent);
   if(g_symbols_at > 0)
      text += " (at " + TimeToString(g_symbols_at, TIME_SECONDS) + ")";
   text += " | Bars sent: " + IntegerToString(g_bars_sent);
   text += " | Deals sent: " + IntegerToString(g_deals_sent);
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
   if(TradeModeText() != "demo")
      Print("AlgoBridge: this is NOT a demo account. This version only reads; later versions will refuse to trade on it.");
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
   ShowStatus();
  }

//+------------------------------------------------------------------+
//| Required handler. The bridge works from the timer, not from ticks. |
//+------------------------------------------------------------------+
void OnTick()
  {
  }
//+------------------------------------------------------------------+
