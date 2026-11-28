//+------------------------------------------------------------------+
//| AlgoBridge.mq5 — step 0: connection test (docs/29_MT5_BRIDGE.md)  |
//|                                                                  |
//| Reports this terminal's account facts and the chart symbol's     |
//| price to the Algo Platform backend about once a second.          |
//| THIS VERSION NEVER SENDS, CHANGES OR CLOSES AN ORDER.            |
//|                                                                  |
//| Setup:                                                           |
//|  1. Tools > Options > Expert Advisors > "Allow WebRequest for    |
//|     listed URL": add the address in InpServerUrl (no path).      |
//|  2. Attach to any chart and fill in the two inputs.              |
//+------------------------------------------------------------------+
#property copyright "Algo Platform (personal use)"
#property version   "0.10"
#property strict
#property description "Bridge to the Algo Platform backend. Step 0: reports only, places no orders."

#define BRIDGE_VERSION "0.1.0"

input string InpServerUrl    = "http://192.168.1.10:8000"; // Backend address (no trailing slash)
input string InpToken        = "";                          // Pairing token from the app
input int    InpIntervalMs   = 1000;                        // Milliseconds between check-ins (250-5000)
input int    InpTimeoutMs    = 3000;                        // Request timeout in milliseconds

string g_status      = "starting";
int    g_ok_count    = 0;
int    g_fail_count  = 0;
ulong  g_last_ms     = 0;     // duration of the last request
datetime g_last_ok   = 0;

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
//| The check-in body. Money and prices are strings, never numbers.   |
//+------------------------------------------------------------------+
string BuildBody()
  {
   string body = "{";
   body += "\"token\":" + JsonText(InpToken) + ",";
   body += "\"bridge_version\":" + JsonText(BRIDGE_VERSION) + ",";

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
   body += "\"balance\":" + JsonText(DoubleToString(AccountInfoDouble(ACCOUNT_BALANCE), 2)) + ",";
   body += "\"equity\":" + JsonText(DoubleToString(AccountInfoDouble(ACCOUNT_EQUITY), 2));
   body += "}";

   MqlTick tick;
   if(SymbolInfoTick(_Symbol, tick) && tick.bid > 0 && tick.ask >= tick.bid)
     {
      int digits = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
      body += ",\"quote\":{";
      body += "\"symbol\":" + JsonText(_Symbol) + ",";
      body += "\"bid\":" + JsonText(DoubleToString(tick.bid, digits)) + ",";
      body += "\"ask\":" + JsonText(DoubleToString(tick.ask, digits)) + ",";
      body += "\"time_msc\":" + IntegerToString(tick.time_msc) + ",";
      body += "\"digits\":" + IntegerToString(digits);
      body += "}";
     }
   body += "}";
   return body;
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

   string url = InpServerUrl + "/api/v1/mt5/bridge/check-in";
   string headers = "Content-Type: application/json\r\nAccept: application/json\r\n";
   string body = BuildBody();

   uchar data[];
   int len = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(len > 0)
      ArrayResize(data, len - 1);          // drop the terminating zero

   uchar result[];
   string result_headers = "";
   ulong started = GetTickCount64();
   ResetLastError();
   int status = WebRequest("POST", url, headers, InpTimeoutMs, data, result, result_headers);
   g_last_ms = GetTickCount64() - started;

   if(status == -1)
     {
      int err = GetLastError();
      g_fail_count++;
      if(err == 4014)
         g_status = "blocked: add " + InpServerUrl + " under Tools > Options > Expert Advisors > Allow WebRequest";
      else
         g_status = "cannot reach the backend (error " + IntegerToString(err) + "). Check the address and the network.";
      return;
     }

   if(status == 200)
     {
      g_ok_count++;
      g_last_ok = TimeLocal();
      g_status = "connected";
      return;
     }

   g_fail_count++;
   if(status == 401)
      g_status = "the backend does not know this token: create or rotate it in the app";
   else if(status == 422)
      g_status = "the backend refused the report (422): " + StringSubstr(CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8), 0, 160);
   else if(status == 429)
      g_status = "calling too often: raise InpIntervalMs";
   else
      g_status = "backend answered " + IntegerToString(status);
  }

//+------------------------------------------------------------------+
void ShowStatus()
  {
   string text = "AlgoBridge " + BRIDGE_VERSION + " (step 0: reports only, no orders)\n";
   text += "Status: " + g_status + "\n";
   text += "Account: " + IntegerToString(AccountInfoInteger(ACCOUNT_LOGIN)) + " · " + TradeModeText() + " · " + AccountInfoString(ACCOUNT_SERVER) + "\n";
   text += "Check-ins ok/failed: " + IntegerToString(g_ok_count) + "/" + IntegerToString(g_fail_count);
   text += " · last took " + IntegerToString((long)g_last_ms) + " ms";
   if(g_last_ok > 0)
      text += " · last ok " + TimeToString(g_last_ok, TIME_SECONDS);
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
      Print("AlgoBridge: this is NOT a demo account. This version reports only; later versions will refuse to trade on it.");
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
