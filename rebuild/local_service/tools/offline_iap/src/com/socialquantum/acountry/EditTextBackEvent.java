package com.socialquantum.acountry;

import android.content.Context;
import android.view.KeyEvent;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.EditText;

/**
 * Megapolis 4.07 EditText bridge fixing IME key forwarding for desktop/physical keyboards.
 *
 * The stock 4.07 class mistakenly called `return super.dispatchKeyEvent(event)` inside
 * `onKeyPreIme()`, which consumed every hardware/SDK/UHID key event directly in the EditText
 * before Android's active IME (e.g. Google Pinyin / Fcitx5) could compose CJK text.
 * Returning `super.onKeyPreIme(keyCode, event)` restores standard Android IME routing, while
 * `onKeyDown`/`onKeyUp` forward unconsumed physical Enter and Escape keys to PlatformUI.
 */
class EditTextBackEvent extends EditText {
    private EditTextImeBackListener mOnImeBack;
    private EditTextSelectionChangedListener mOnSelectionChanged;
    private boolean mEnterKeyDown = false;
    private boolean mEscapeKeyDown = false;

    public EditTextBackEvent(Context context) {
        super(context);
    }

    @Override
    public boolean onKeyPreIme(int keyCode, KeyEvent event) {
        if (event != null && event.getKeyCode() == KeyEvent.KEYCODE_BACK && event.getAction() == KeyEvent.ACTION_UP) {
            Logger.info("[platform] back pressed on keyboard with text: " + getText().toString());
            if (this.mOnImeBack != null) {
                this.mOnImeBack.onImeBack(this, getText().toString());
            }
        }
        return super.onKeyPreIme(keyCode, event);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_ENTER || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
            if (event == null || event.getRepeatCount() == 0) {
                this.mEnterKeyDown = true;
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_ESCAPE) {
            if (event == null || event.getRepeatCount() == 0) {
                this.mEscapeKeyDown = true;
            }
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    @Override
    public boolean onKeyUp(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_ENTER || keyCode == KeyEvent.KEYCODE_NUMPAD_ENTER) {
            if (this.mEnterKeyDown) {
                this.mEnterKeyDown = false;
                onEditorAction(EditorInfo.IME_ACTION_DONE);
                hideSoftKeyboard();
            }
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_ESCAPE) {
            if (this.mEscapeKeyDown) {
                this.mEscapeKeyDown = false;
                Logger.info("[platform] escape pressed on keyboard with text: " + getText().toString());
                if (this.mOnImeBack != null) {
                    this.mOnImeBack.onImeBack(this, getText().toString());
                }
                hideSoftKeyboard();
            }
            return true;
        }
        return super.onKeyUp(keyCode, event);
    }

    private void hideSoftKeyboard() {
        InputMethodManager imm = (InputMethodManager) getContext().getSystemService(Context.INPUT_METHOD_SERVICE);
        if (imm != null) {
            imm.hideSoftInputFromWindow(getWindowToken(), 0);
        }
    }

    @Override
    public void onSelectionChanged(int start, int end) {
        if (this.mOnSelectionChanged != null) {
            this.mOnSelectionChanged.onSelectionChanged(this, getText(), start, end);
        }
    }

    public void setOnEditTextImeBackListener(EditTextImeBackListener listener) {
        this.mOnImeBack = listener;
    }

    public void setOnEditTextSelectionChangedListener(EditTextSelectionChangedListener listener) {
        this.mOnSelectionChanged = listener;
    }
}
