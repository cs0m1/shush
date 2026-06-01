package com.shush

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager

/**
 * Finds the Shush laptop server on the local network automatically via mDNS
 * (the server advertises `_shush._tcp`). When found, calls [onFound] with a
 * ready-to-use `ws://host:port` URL — so the user never has to type an address.
 *
 * Falls back silently if discovery isn't available; the manual address still works.
 */
class ServerDiscovery(
    context: Context,
    private val onFound: (String) -> Unit,
) {
    private val appContext = context.applicationContext
    private val nsd = appContext.getSystemService(Context.NSD_SERVICE) as NsdManager
    private val wifi = appContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
    private var lock: WifiManager.MulticastLock? = null
    private var listener: NsdManager.DiscoveryListener? = null
    private var resolving = false

    fun start() {
        if (listener != null) return
        lock = runCatching {
            wifi.createMulticastLock("shush-mdns").apply {
                setReferenceCounted(true); acquire()
            }
        }.getOrNull()

        val l = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(service: NsdServiceInfo) {
                if (service.serviceType.contains("shush") && !resolving) {
                    resolving = true
                    runCatching { nsd.resolveService(service, resolveListener()) }
                }
            }
            override fun onServiceLost(service: NsdServiceInfo) {}
            override fun onDiscoveryStarted(serviceType: String) {}
            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        listener = l
        runCatching {
            nsd.discoverServices("_shush._tcp", NsdManager.PROTOCOL_DNS_SD, l)
        }
    }

    private fun resolveListener() = object : NsdManager.ResolveListener {
        override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {
            resolving = false
        }
        override fun onServiceResolved(info: NsdServiceInfo) {
            resolving = false
            val host = info.host?.hostAddress ?: return
            onFound("ws://$host:${info.port}")
        }
    }

    fun stop() {
        listener?.let { runCatching { nsd.stopServiceDiscovery(it) } }
        listener = null
        lock?.let { runCatching { it.release() } }
        lock = null
    }
}
