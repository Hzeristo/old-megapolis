package com.socialquantum.acountry.iap;

import android.content.Intent;
import com.socialquantum.acountry.ACountry;
import java.util.HashMap;

/** Compile-time stub only; never packaged into DEX. */
public abstract class PaymentSystem {
    public ACountry mActivity;

    public PaymentSystem(ACountry activity) {
        this.mActivity = activity;
    }

    public abstract int getPaymentSystem();
    public abstract boolean goToPurchaseInstallPage();
    public abstract int isPurchaseAvailable();
    public abstract boolean isQueryPricesSupported();
    public abstract void onUiCreated();
    public abstract boolean purchase(String str);
    public abstract boolean start();
    public abstract void stop();

    public void destroy() {}
    public boolean QueryPrices(String[] elements) { return false; }
    public String getVersion() { return ""; }
    public boolean onPurchaseComplete(String productID, String transaction) { return false; }
    public void onPurchaseError(String productID, int purchaseStatus) {}
    public void OnLoadPriceComplete(HashMap<String, String> prices, HashMap<String, String> amounts, HashMap<String, String> currencies) {}
    public void onActivityResult(int requestCode, int resultCode, Intent data) {}
}
