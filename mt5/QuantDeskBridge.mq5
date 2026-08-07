#property copyright "QuantDesk"
#property version   "1.00"
#property strict

input string QuantDeskHost = "127.0.0.1";
input ushort QuantDeskPort = 15555;
input string QuantDeskSymbol = "XAUUSD";

int socket_handle = INVALID_HANDLE;
ulong sequence = 0;

bool ConnectBridge()
{
   if(socket_handle != INVALID_HANDLE && SocketIsConnected(socket_handle)) return true;
   if(socket_handle != INVALID_HANDLE) SocketClose(socket_handle);
   socket_handle = SocketCreate();
   if(socket_handle == INVALID_HANDLE) return false;
   return SocketConnect(socket_handle, QuantDeskHost, QuantDeskPort, 50);
}

int OnInit()
{
   EventSetTimer(1);
   ConnectBridge();
   return INIT_SUCCEEDED;
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   if(socket_handle != INVALID_HANDLE) SocketClose(socket_handle);
}

void OnTimer()
{
   ConnectBridge();
}

void OnTick()
{
   if(!ConnectBridge()) return;
   MqlTick tick;
   if(!SymbolInfoTick(_Symbol, tick)) return;
   sequence++;
   string payload = StringFormat(
      "{\"version\":1,\"symbol\":\"%s\",\"seq\":%I64u,\"time_msc\":%I64d,"
      "\"bid\":%.8f,\"ask\":%.8f,\"last\":%.8f,\"volume_real\":%.4f,\"flags\":%u}\n",
      QuantDeskSymbol, sequence, tick.time_msc, tick.bid, tick.ask, tick.last,
      tick.volume_real, tick.flags);
   uchar bytes[];
   int size = StringToCharArray(payload, bytes, 0, WHOLE_ARRAY, CP_UTF8) - 1;
   if(size > 0) SocketSend(socket_handle, bytes, size);
}
