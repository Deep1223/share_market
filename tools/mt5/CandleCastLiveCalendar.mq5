// Read-only economic calendar collector. No trading, network, DLL or account operations.
// Attach to one MT5 chart; the terminal restores it with that chart on subsequent starts.
#property strict
#property version "1.00"
input string OutputFile = "candlecast_calendar_live.csv";

string Number(long value) { return value == LONG_MIN ? "" : DoubleToString(value / 1000000.0, 6); }
string Clean(string text) {
   StringReplace(text,";",","); StringReplace(text,"\r"," "); StringReplace(text,"\n"," ");
   return text;
}

void Snapshot() {
   if(!TerminalInfoInteger(TERMINAL_CONNECTED)) return;
   string temporary=OutputFile+".tmp";
   int file=FileOpen(temporary,FILE_WRITE|FILE_TXT|FILE_ANSI|FILE_COMMON,0,CP_UTF8);
   if(file==INVALID_HANDLE) { Print("CandleCast calendar open failed: ",GetLastError()); return; }
   FileWriteString(file,"value_id;event_id;scheduled_server_seconds;observed_utc_ms;currency;event;importance;actual;forecast;previous;revision\n");
   string currencies[]={"USD","EUR","GBP"};
   bool complete=true;
   datetime server_now=TimeTradeServer();
   for(int c=0;c<ArraySize(currencies);c++) {
      MqlCalendarValue values[];
      int n=CalendarValueHistory(values,server_now-7*86400,server_now+7*86400,NULL,currencies[c]);
      if(n<0) { complete=false; Print("CandleCast calendar unavailable: ",currencies[c]," ",GetLastError()); break; }
      for(int i=0;i<n;i++) {
         MqlCalendarEvent event;
         if(!CalendarEventById(values[i].event_id,event)) { complete=false; break; }
         if(event.importance<CALENDAR_IMPORTANCE_MODERATE || event.type==CALENDAR_TYPE_HOLIDAY) continue;
         string line=StringFormat("%I64u;%I64u;%I64d;%I64d;%s;%s;%d;%s;%s;%s;%d\n",
            values[i].id,values[i].event_id,(long)values[i].time,(long)TimeGMT()*1000,currencies[c],
            Clean(event.name),(int)event.importance,Number(values[i].actual_value),Number(values[i].forecast_value),
            Number(values[i].prev_value),values[i].revision);
         FileWriteString(file,line);
      }
      if(!complete) break;
   }
   FileFlush(file); FileClose(file);
   if(complete && !FileMove(temporary,FILE_COMMON,OutputFile,FILE_COMMON|FILE_REWRITE))
      Print("CandleCast calendar publish failed: ",GetLastError());
}
int OnInit() { EventSetTimer(30); Snapshot(); return INIT_SUCCEEDED; }
void OnTimer() { Snapshot(); }
void OnDeinit(const int reason) { EventKillTimer(); }
