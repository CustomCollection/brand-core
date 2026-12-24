/**
 * Application-wide constants.
 */

export const BRAND_NAME = process.env.NEXT_PUBLIC_BRAND_NAME || 'CustomCollection';

export const GUEST_CART_KEY = 'cc_guest_cart';
export const GUEST_CART_ID_KEY = 'cc_guest_cart_id';

export const ITEMS_PER_PAGE = 12;

export const FREE_SHIPPING_THRESHOLD = 999;
export const SHIPPING_CHARGE = 99;

export const ORDER_STATUSES = {
  pending_review: {
    label: 'Order Received',
    color: 'warning',
    description: "We've received your order and are verifying your design",
    stepIndex: 0,
  },
  confirmed_by_call: {
    label: 'Order Confirmed',
    color: 'info',
    description: 'Confirmed and getting ready for printing',
    stepIndex: 1,
  },
  approved_sending: {
    label: 'Preparing to Print',
    color: 'info',
    description: 'Sending your custom artwork to our print studio',
    stepIndex: 1,
  },
  sent_to_qikink: {
    label: 'Order Confirmed',
    color: 'info',
    description: 'Confirmed — queued at our print studio',
    stepIndex: 1,
  },
  qikink_failed: {
    label: 'Processing Order',
    color: 'warning',
    description: 'Being reviewed by our team',
    stepIndex: 0,
  },
  pending: {
    label: 'Order Received',
    color: 'warning',
    description: "We've received your order and are verifying your details",
    stepIndex: 0,
  },
  confirmed: {
    label: 'Order Confirmed',
    color: 'info',
    description: 'Confirmed and getting ready for printing',
    stepIndex: 1,
  },
  printing: {
    label: 'Printing',
    color: 'info',
    description: 'Your custom design is being printed',
    stepIndex: 2,
  },
  packed: {
    label: 'Packed & QC',
    color: 'info',
    description: 'Quality-checked and packed',
    stepIndex: 3,
  },
  shipped: {
    label: 'Dispatched / In Transit',
    color: 'info',
    description: 'On the way to you',
    stepIndex: 4,
  },
  out_for_delivery: {
    label: 'Out for Delivery',
    color: 'info',
    description: 'Arriving today',
    stepIndex: 5,
  },
  delivered: {
    label: 'Delivered',
    color: 'success',
    description: 'Delivered successfully',
    stepIndex: 6,
  },
  cancelled: {
    label: 'Cancelled',
    color: 'error',
    description: 'Order cancelled',
    stepIndex: -1,
  },
  returned: {
    label: 'Returned',
    color: 'error',
    description: 'Order returned',
    stepIndex: -1,
  },
};

export const ORDER_STATUS_STEPS = [
  { key: 'pending_review', label: 'Order Received' },
  { key: 'confirmed', label: 'Order Confirmed' },
  { key: 'printing', label: 'Printing' },
  { key: 'packed', label: 'Packed & QC' },
  { key: 'shipped', label: 'Dispatched / In Transit' },
  { key: 'out_for_delivery', label: 'Out for Delivery' },
  { key: 'delivered', label: 'Delivered' },
];

export const SORT_OPTIONS = [
  { label: 'Newest', value: '-created_at' },
  { label: 'Oldest', value: 'created_at' },
  { label: 'Price: Low to High', value: 'price' },
  { label: 'Price: High to Low', value: '-price' },
  { label: 'Name A–Z', value: 'name' },
];

export const PAYMENT_METHODS = {
  razorpay: 'razorpay',
  cod: 'cod',
};

export const TOAST_DURATION = 4000;

export const IMAGE_DOMAINS = ['s3.ap-south-1.amazonaws.com', 'res.cloudinary.com', 'images.unsplash.com'];
