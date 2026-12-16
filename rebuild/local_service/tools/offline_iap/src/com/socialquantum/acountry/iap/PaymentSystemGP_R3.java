package com.socialquantum.acountry.iap;

import android.content.Intent;
import android.os.Handler;
import android.os.Looper;
import com.socialquantum.acountry.ACountry;
import com.socialquantum.acountry.Logger;
import java.util.HashMap;
import java.util.concurrent.atomic.AtomicInteger;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Single-player offline replacement for Google Play Billing (PaymentSystemGP_R3).
 *
 * Keeps libaCity.so 100% untouched: reports billing available, returns "$0.00"
 * local prices for all native Bank SKUs, and routes taps on any coin/megabuck
 * pack directly into InAppPurchase.onPurchaseComplete -> native verify_purchase
 * -> local authoritative SQLite gateway.
 */
public class PaymentSystemGP_R3 extends PaymentSystem {
    public static final int RC_REQUEST = 9843603;
    private static final AtomicInteger sOrderSeq = new AtomicInteger(0);
    private boolean mStarted;

    public PaymentSystemGP_R3(ACountry activity) {
        super(activity);
        this.mStarted = false;
    }

    @Override
    public int getPaymentSystem() {
        return 0;
    }

    @Override
    public String getVersion() {
        return "3";
    }

    @Override
    public boolean start() {
        this.mStarted = true;
        Logger.info("[PS_OFFLINE_LOCAL] Offline single-player payment system ready.");
        return true;
    }

    @Override
    public void stop() {
    }

    @Override
    public void destroy() {
        this.mStarted = false;
    }

    @Override
    public void onUiCreated() {
    }

    @Override
    public int isPurchaseAvailable() {
        return 0;
    }

    @Override
    public boolean isQueryPricesSupported() {
        return true;
    }

    @Override
    public boolean goToPurchaseInstallPage() {
        return true;
    }

    @Override
    public void onActivityResult(int requestCode, int resultCode, Intent data) {
    }

    @Override
    public boolean QueryPrices(final String[] elements) {
        if (elements == null || elements.length == 0) {
            return false;
        }
        final String[] skus = elements.clone();
        new Handler(Looper.getMainLooper()).post(new Runnable() {
            @Override
            public void run() {
                HashMap<String, String> prices = new HashMap<String, String>();
                HashMap<String, String> amounts = new HashMap<String, String>();
                HashMap<String, String> currencies = new HashMap<String, String>();
                for (int i = 0; i < skus.length; i++) {
                    String sku = skus[i];
                    if (sku != null && sku.length() > 0) {
                        prices.put(sku, "$0.00");
                        amounts.put(sku, "0.00");
                        currencies.put(sku, "USD");
                    }
                }
                if (prices.size() > 0) {
                    Logger.info("[PS_OFFLINE_LOCAL] Loaded " + prices.size() + " offline bank prices.");
                    OnLoadPriceComplete(prices, amounts, currencies);
                }
            }
        });
        return true;
    }

    @Override
    public boolean purchase(final String productID) {
        if (productID == null || productID.length() == 0) {
            Logger.error("[PS_OFFLINE_LOCAL] Empty productID");
            return false;
        }
        Logger.info("[PS_OFFLINE_LOCAL] Direct single-player purchase: " + productID);
        new Handler(Looper.getMainLooper()).post(new Runnable() {
            @Override
            public void run() {
                long nowMs = System.currentTimeMillis();
                String orderId = "LOCAL." + nowMs + "." + sOrderSeq.incrementAndGet();
                JSONObject signedObj = new JSONObject();
                JSONObject outerObj = new JSONObject();
                try {
                    signedObj.put("orderId", orderId);
                    signedObj.put("packageName", "com.socialquantum.acity");
                    signedObj.put("productId", productID);
                    signedObj.put("purchaseTime", nowMs);
                    signedObj.put("purchaseState", 0);
                    signedObj.put("purchaseToken", "local_token_" + orderId);

                    outerObj.put("signedData", signedObj.toString());
                    outerObj.put("orderId", orderId);
                    outerObj.put("signedData_signature", "local_offline_sig");
                } catch (JSONException e) {
                    Logger.error("[PS_OFFLINE_LOCAL] JSON error: " + e.toString());
                    onPurchaseError(productID, -1);
                    return;
                }
                boolean ok = onPurchaseComplete(productID, outerObj.toString());
                Logger.info("[PS_OFFLINE_LOCAL] onPurchaseComplete(" + productID + ", " + orderId + ") -> " + ok);
            }
        });
        return true;
    }
}
